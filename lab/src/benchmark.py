from __future__ import annotations

import json
import tempfile
import unicodedata
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from agent_advanced import AdvancedAgent
from agent_baseline import BaselineAgent
from config import load_config


@dataclass
class BenchmarkRow:
    agent_name: str
    agent_tokens_only: int
    prompt_tokens_processed: int
    recall_score: float
    response_quality: float
    memory_growth_bytes: int
    compactions: int


COLUMNS = (
    "Agent",
    "Agent tokens only",
    "Prompt tokens processed",
    "Cross-session recall",
    "Response quality",
    "Memory growth (bytes)",
    "Compactions",
)

# Câu trả lời kiểu "không biết" (dùng cho heuristic quality).
_UNKNOWN_PHRASES = ("chưa có thông tin", "không biết", "chưa biết")


def _norm(text: str) -> str:
    return unicodedata.normalize("NFC", text or "").casefold()


def load_conversations(path: Path) -> list[dict[str, Any]]:
    """Đọc file JSON dataset (list các conversation: id, user_id, turns, recall_questions)."""

    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, list):
        raise ValueError(f"{path} phải chứa một JSON array")
    return data


def recall_points(answer: str, expected: list[str]) -> float:
    """1 nếu có đủ mọi chuỗi expected, 0.5 nếu có một phần, 0 nếu không có / expected rỗng.

    So khớp sau khi chuẩn hoá NFC + casefold.
    """

    if not expected:
        return 0
    text = _norm(answer)
    hits = sum(1 for item in expected if _norm(item) in text)
    if hits == len(expected):
        return 1
    return 0.5 if hits else 0


def heuristic_quality(answer: str, expected: list[str]) -> float:
    """Điểm chất lượng heuristic 0-5 cho chế độ offline (KHÔNG phải đánh giá ngữ nghĩa).

    - 0-3 điểm: 3 x recall_points (đúng fact được hỏi là quan trọng nhất)
    - +1 điểm: độ dài hợp lý, 10-500 ký tự (không cụt, không lan man)
    - +1 điểm: không phải câu kiểu "chưa có thông tin / không biết"
    Câu trả lời rỗng = 0.
    """

    text = (answer or "").strip()
    if not text:
        return 0.0
    score = 3 * recall_points(text, expected)
    if 10 <= len(text) <= 500:
        score += 1
    if not any(phrase in _norm(text) for phrase in _UNKNOWN_PHRASES):
        score += 1
    return float(max(0.0, min(5.0, score)))


def run_agent_benchmark(agent_name: str, agent, conversations: list[dict[str, Any]], config) -> BenchmarkRow:
    """Chạy một agent qua toàn bộ suite.

    1. Mỗi conversation: nạp các turn vào một thread train riêng.
    2. Ngay sau đó hỏi từng recall question, MỖI câu một thread mới tinh.
    3. Cộng token / prompt token / compaction trên MỌI thread (train + recall).
    4. Recall và quality lấy trung bình trên tất cả câu hỏi.
    5. Memory growth = tổng kích thước profile cuối suite - đầu suite, trên mọi user của suite.
    Agent chỉ nhận `question`, không bao giờ nhận `expected_contains`.
    """

    users = list(dict.fromkeys(conv["user_id"] for conv in conversations))
    start_sizes = {user: agent.memory_file_size(user) for user in users}

    threads: list[str] = []
    recall_scores: list[float] = []
    quality_scores: list[float] = []

    for conv_index, conv in enumerate(conversations):
        conv_id = str(conv.get("id", conv_index))
        user_id = conv["user_id"]

        train_thread = f"{agent_name}:{conv_id}:train"
        threads.append(train_thread)
        for turn in conv.get("turns", []):
            agent.reply(user_id, train_thread, turn)

        for q_index, item in enumerate(conv.get("recall_questions", [])):
            recall_thread = f"{agent_name}:{conv_id}:recall:{q_index}"
            threads.append(recall_thread)
            answer = agent.reply(user_id, recall_thread, item["question"])["response"]
            expected = item.get("expected_contains", [])
            recall_scores.append(recall_points(answer, expected))
            quality_scores.append(heuristic_quality(answer, expected))

    def average(values: list[float]) -> float:
        return sum(values) / len(values) if values else 0.0

    return BenchmarkRow(
        agent_name=agent_name,
        agent_tokens_only=sum(agent.token_usage(t) for t in threads),
        prompt_tokens_processed=sum(agent.prompt_token_usage(t) for t in threads),
        recall_score=round(average(recall_scores), 4),
        response_quality=round(average(quality_scores), 4),
        memory_growth_bytes=sum(agent.memory_file_size(u) - start_sizes[u] for u in users),
        compactions=sum(agent.compaction_count(t) for t in threads),
    )


def format_rows(rows: list[BenchmarkRow]) -> str:
    """Bảng markdown với 6 cột metric."""

    lines = [
        "| " + " | ".join(COLUMNS) + " |",
        "|" + "|".join(["---"] + ["---:"] * (len(COLUMNS) - 1)) + "|",
    ]
    for row in rows:
        cells = [
            row.agent_name,
            str(row.agent_tokens_only),
            str(row.prompt_tokens_processed),
            f"{row.recall_score:.2f}",
            f"{row.response_quality:.2f}",
            str(row.memory_growth_bytes),
            str(row.compactions),
        ]
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


def run_suite(config, conversations: list[dict[str, Any]]) -> list[BenchmarkRow]:
    """Chạy Baseline và Advanced trên cùng dữ liệu, mỗi agent một state tạm sạch."""

    rows: list[BenchmarkRow] = []
    with tempfile.TemporaryDirectory(prefix="day18-bench-") as tmp:
        for name, agent_cls in (("Baseline", BaselineAgent), ("Advanced", AdvancedAgent)):
            state_dir = Path(tmp) / name.lower()
            state_dir.mkdir(parents=True, exist_ok=True)
            suite_config = replace(config, state_dir=state_dir)
            agent = agent_cls(suite_config, force_offline=True)
            rows.append(run_agent_benchmark(name, agent, conversations, suite_config))
    return rows  # thư mục tạm tự bị xoá khi ra khỏi `with`


def main() -> None:
    """Chạy 2 suite (Standard, Long-Context Stress) và in bảng so sánh Baseline vs Advanced."""

    root = Path(__file__).resolve().parents[2]
    config = load_config(root)
    data_dir = root / "lab" / "raw-data"

    suites = (
        ("Standard benchmark", data_dir / "conversations.json"),
        ("Long-context stress benchmark", data_dir / "advanced_long_context.json"),
    )
    print(
        f"Offline mode | compact_threshold_tokens={config.compact_threshold_tokens} "
        f"| compact_keep_messages={config.compact_keep_messages}"
    )
    for title, path in suites:
        conversations = load_conversations(path)
        turns = sum(len(c.get("turns", [])) for c in conversations)
        questions = sum(len(c.get("recall_questions", [])) for c in conversations)
        print(f"\n## {title} ({len(conversations)} conversations, {turns} turns, {questions} recall questions)\n")
        print(format_rows(run_suite(config, conversations)))


if __name__ == "__main__":
    main()
