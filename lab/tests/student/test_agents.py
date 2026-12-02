from __future__ import annotations

import unicodedata
from dataclasses import replace
from pathlib import Path

import pytest

from agent_advanced import AdvancedAgent
from agent_baseline import BaselineAgent
from config import load_config
from memory_store import CompactMemoryManager, UserProfileStore, estimate_tokens


def make_config(tmp_path: Path):
    """Config cô lập cho test: state nằm trong tmp_path, ngưỡng compact thấp để nén nhanh."""

    state_dir = tmp_path / "state"
    state_dir.mkdir(parents=True, exist_ok=True)
    return replace(load_config(), state_dir=state_dir, compact_threshold_tokens=60, compact_keep_messages=2)


def norm(text: str) -> str:
    return unicodedata.normalize("NFC", text).casefold()


def ask(agent, user: str, thread: str, message: str) -> str:
    result = agent.reply(user, thread, message)
    assert isinstance(result, dict) and isinstance(result["response"], str)
    return norm(result["response"])


def test_user_markdown_read_write_edit(tmp_path: Path) -> None:
    """User.md: tạo, đọc lại từ instance mới, sửa đúng 1 lần, cập nhật fact có cấu trúc."""

    store = UserProfileStore(make_config(tmp_path).state_dir / "profiles")
    assert store.read_text("lan") == "" and store.file_size("lan") == 0  # chưa có file thì không tạo

    path = store.write_text("lan", "# Profile\n- location: Huế\n- note: Huế mưa nhiều\n")
    assert path.name == "User.md" and path.exists()
    assert UserProfileStore(store.root_dir).read_text("lan").startswith("# Profile")

    assert store.edit_text("lan", "Huế", "Đà Lạt") is True
    assert store.read_text("lan").count("Đà Lạt") == 1 and store.read_text("lan").count("Huế") == 1
    assert store.edit_text("lan", "không có chuỗi này", "x") is False

    size_before = store.file_size("lan")
    assert store.upsert_facts("lan", {"name": "Lan"}) is True
    assert store.facts("lan")["name"] == "Lan"
    assert "Huế mưa nhiều" in store.read_text("lan")  # ghi chú tự do không bị mất
    assert store.file_size("lan") > size_before
    assert store.upsert_facts("lan", {"name": "Lan"}) is False  # không đổi thì không ghi lại


def test_compact_trigger(tmp_path: Path) -> None:
    """Thread dài phải nén, giữ đúng các tin gần nhất, summary vẫn còn fact cũ, thread khác không bị ảnh hưởng."""

    config = make_config(tmp_path)
    manager = CompactMemoryManager(config.compact_threshold_tokens, config.compact_keep_messages)
    manager.append("long", "user", "Mình tên là Hoàng Mai.")
    for index in range(12):
        manager.append("long", "user", f"Đoạn bối cảnh dài số {index}. " * 8)

    ctx = manager.context("long")
    assert manager.compaction_count("long") >= 2
    assert ctx["compactions"] == manager.compaction_count("long")
    assert len(ctx["messages"]) == config.compact_keep_messages
    assert ctx["messages"][-1]["content"].startswith("Đoạn bối cảnh dài số 11.")
    assert "hoàng mai" in norm(ctx["summary"])  # fact cũ sống sót qua nhiều lần nén
    raw_history = estimate_tokens("Mình tên là Hoàng Mai.") + 12 * estimate_tokens("Đoạn bối cảnh dài số 0. " * 8)
    assert estimate_tokens(ctx["summary"]) < raw_history
    assert manager.compaction_count("other") == 0


def test_cross_session_recall(tmp_path: Path) -> None:
    """Advanced nhớ qua thread mới VÀ instance mới; Baseline quên. Có thêm ca đính chính + nhiễu."""

    config = make_config(tmp_path)
    advanced = AdvancedAgent(config, force_offline=True)
    baseline = BaselineAgent(config, force_offline=True)
    for message in (
        "Mình tên là Trần Bảo. Mình đang sống ở Cần Thơ và làm data engineer.",
        "Mình không còn ở Cần Thơ nữa, giờ mình chuyển sang sống ở Vũng Tàu.",
        "Tuần sau mình đi công tác Singapore ba ngày.",
    ):
        advanced.reply("bao", "learn", message)
        baseline.reply("bao", "learn", message)

    restarted = AdvancedAgent(config, force_offline=True)
    answer = ask(restarted, "bao", "fresh", "Mình tên gì, đang ở đâu và làm nghề gì?")
    assert "trần bảo" in answer and "vũng tàu" in answer and "data engineer" in answer
    assert "cần thơ" not in answer and "singapore" not in answer

    assert "trần bảo" in ask(baseline, "bao", "learn", "Mình tên gì?")  # cùng thread: còn nhớ
    fresh = ask(baseline, "bao", "fresh", "Mình tên gì và đang ở đâu?")
    assert "trần bảo" not in fresh and "vũng tàu" not in fresh
    assert baseline.memory_file_size("bao") == 0

    assert "trần bảo" not in ask(restarted, "nguoi_khac", "fresh", "Mình tên gì?")  # tách user


@pytest.mark.parametrize("user_id", ["../../escape", "..\\escape", "C:/escape", "a/b"])
def test_profile_path_stays_inside_root(tmp_path: Path, user_id: str) -> None:
    """Ca ngoài dataset: user_id độc hại không được ghi ra ngoài thư mục profiles."""

    store = UserProfileStore(tmp_path / "profiles")
    path = store.write_text(user_id, "x")
    assert path.resolve().is_relative_to(store.root_dir.resolve())
    assert store.path_for(user_id) != store.path_for("escape")


def test_compact_reduces_prompt_load_on_long_thread(tmp_path: Path) -> None:
    """Cùng một thread dài: Advanced (có compact) xử lý ít prompt token hơn Baseline (gửi lại toàn bộ)."""

    config = make_config(tmp_path)
    baseline = BaselineAgent(config, force_offline=True)
    advanced = AdvancedAgent(config, force_offline=True)
    for index in range(30):
        text = f"Lượt {index}: ghi chú dài về pipeline dữ liệu và kiến trúc agent. " * 5
        baseline.reply("reader", "long", text)
        advanced.reply("reader", "long", text)

    assert advanced.compaction_count("long") > 0 and baseline.compaction_count("long") == 0
    base_load = baseline.prompt_token_usage("long")
    adv_load = advanced.prompt_token_usage("long")
    assert 0 < adv_load < base_load
    assert adv_load < base_load / 2  # với 30 lượt, compact phải tiết kiệm rõ rệt
    # Hai agent cùng nhận một input, nên token của riêng user + agent phải gần bằng nhau.
    assert abs(advanced.token_usage("long") - baseline.token_usage("long")) < baseline.token_usage("long") * 0.2
