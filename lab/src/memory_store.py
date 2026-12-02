from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path

from vi_text import find_known_locations, normalize_text, split_sentences

# Schema gợi ý (CHO SẴN): các field mà câu hỏi recall trong `lab/raw-data/` cần tới.
# Không bắt buộc lưu đúng dạng key-value này (lưu câu khẳng định nguyên văn rồi truy xuất
# theo từ khoá cũng được); tách fact thành field có cấu trúc là hướng bonus "Entity extraction".
PROFILE_FIELDS = {
    "name": "Tên",
    "location": "Nơi ở hiện tại",
    "profession": "Nghề nghiệp hiện tại",
    "response_style": "Style trả lời mong muốn",
    "interests": "Mối quan tâm kỹ thuật",
    "favorite_drink": "Đồ uống yêu thích",
    "favorite_food": "Món ăn yêu thích",
    "pet": "Thú cưng",
}

# Field cộng dồn (gộp giá trị mới vào tập cũ); các field còn lại ghi đè => xử lý đính chính.
ADDITIVE_FIELDS = ("response_style", "interests")


# ---------------------------------------------------------------------------
# Token estimator (dùng CHUNG cho cả Baseline và Advanced)
# ---------------------------------------------------------------------------
def estimate_tokens(text: str) -> int:
    """Ước lượng token ~ 4 ký tự / token sau khi chuẩn hoá NFC và gộp khoảng trắng."""

    cleaned = normalize_text(text or "")
    if not cleaned:
        return 0
    return max(1, (len(cleaned) + 3) // 4)


# ---------------------------------------------------------------------------
# User.md store
# ---------------------------------------------------------------------------
_SAFE_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")
_FACT_LINE = re.compile(r"^- ([a-z_]+): (.*)$")


@dataclass
class UserProfileStore:
    """Persistent storage for `User.md`: mỗi user một file `<root>/<user>/User.md`."""

    root_dir: Path

    def __post_init__(self) -> None:
        self.root_dir = Path(self.root_dir)

    def path_for(self, user_id: str) -> Path:
        uid = normalize_text(str(user_id or ""))
        if not uid:
            raise ValueError("user_id rỗng")
        if _SAFE_ID.fullmatch(uid):
            name = uid
        else:
            # Thay ký tự lạ (/, \, :, ..) bằng "_" + hash của id gốc
            # => không thoát khỏi root_dir và 2 id khác nhau không bao giờ chung file.
            slug = re.sub(r"[^A-Za-z0-9_-]", "_", uid)[:40]
            name = f"{slug}-{hashlib.sha1(uid.encode('utf-8')).hexdigest()[:10]}"
        root = self.root_dir.resolve()
        path = (root / name / "User.md").resolve()
        if not path.is_relative_to(root):
            raise ValueError(f"user_id không an toàn: {user_id!r}")
        return path

    def read_text(self, user_id: str) -> str:
        path = self.path_for(user_id)
        if not path.exists():
            return ""  # chỉ đọc thì không tạo file
        return path.read_text(encoding="utf-8")

    def write_text(self, user_id: str, content: str) -> Path:
        path = self.path_for(user_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(content)
        return path

    def edit_text(self, user_id: str, search_text: str, replacement: str) -> bool:
        content = self.read_text(user_id)
        if not search_text or search_text not in content:
            return False
        updated = content.replace(search_text, replacement, 1)  # đúng 1 lần
        if updated == content:
            return False
        self.write_text(user_id, updated)
        return True

    def file_size(self, user_id: str) -> int:
        path = self.path_for(user_id)
        return path.stat().st_size if path.exists() else 0

    # ---- helper có cấu trúc (dùng ở CP3) ----
    def facts(self, user_id: str) -> dict[str, str]:
        """Đọc các dòng `- key: value` trong User.md thành dict."""

        found: dict[str, str] = {}
        for line in self.read_text(user_id).splitlines():
            match = _FACT_LINE.match(line.strip())
            if match:
                found[match.group(1)] = match.group(2).strip()
        return found

    def upsert_facts(self, user_id: str, updates: dict[str, str]) -> bool:
        """Gộp fact mới vào User.md. Chỉ ghi khi nội dung thực sự đổi; trả True nếu đã ghi."""

        current = self.facts(user_id)
        merged = merge_facts(current, updates)
        if not merged or merged == current:
            return False
        content = self.read_text(user_id)
        full = render_profile(user_id, merged)
        marker = "## Facts"
        facts_section = full[full.index(marker):]
        if marker in content:
            # Giữ nguyên mọi nội dung trước mục Facts (ghi chú tự do...), chỉ dựng lại mục Facts.
            new_content = content.split(marker, 1)[0] + facts_section
        elif content.strip():
            new_content = content.rstrip("\n") + "\n\n" + facts_section
        else:
            new_content = full
        self.write_text(user_id, new_content)
        return True


def merge_facts(current: dict[str, str], updates: dict[str, str]) -> dict[str, str]:
    """Field thường: giá trị mới ghi đè (đính chính). Field cộng dồn: hợp nhất, giữ thứ tự."""

    merged = dict(current)
    for key, value in updates.items():
        value = normalize_text(value)
        if not value:
            continue
        if key in ADDITIVE_FIELDS and merged.get(key):
            merged[key] = _union_csv(merged[key], value)
        else:
            merged[key] = value
    return merged


def _union_csv(old: str, new: str) -> str:
    items = [x.strip() for x in old.split(",") if x.strip()]
    seen = {i.casefold() for i in items}
    for item in (x.strip() for x in new.split(",")):
        if item and item.casefold() not in seen:
            items.append(item)
            seen.add(item.casefold())
    return ", ".join(items)


def render_profile(user_id: str, facts: dict[str, str]) -> str:
    order = [k for k in PROFILE_FIELDS if k in facts] + [k for k in facts if k not in PROFILE_FIELDS]
    lines = [f"# User Profile: {user_id}", "", "## Facts"]
    lines += [f"- {key}: {facts[key]}" for key in order]
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# Fact extraction (heuristic, deterministic)
# ---------------------------------------------------------------------------
_QUESTION_HINTS = (
    "là gì", "tên gì", "ở đâu", "con gì", "nghề gì", "bạn có biết", "phải không",
    "thế nào", "thử nhớ", "có không",
)
_QUESTION_WORD = re.compile(r"(?<!\w)hỏi(?!\w)", re.IGNORECASE)
# Nhiễu: câu đùa, chuyến bay ra họp/công tác, giả định, "đừng lấy ví dụ cũ"
# => không được cập nhật nơi ở / nghề nghiệp.
_NOISE_HINTS = ("đùa", "công tác", "đi họp", "ra họp", "giả sử", "đừng lấy", "đừng nói")
# Phủ định ngay trước giá trị (cách tối đa 3 từ): "không còn ở X", "chứ không còn là X".
_NEG_BEFORE = re.compile(
    r"(không còn|chứ không|không phải|trước đây|trước kia|từng)(\W+\w+){0,3}\W*$", re.IGNORECASE
)
# Dấu hiệu đứng ngay trước địa danh cho biết đó là nơi ở.
_LOC_MARKER = re.compile(
    r"(?:(?<!\w)ở|sống tại|chuyển (?:về|ra|vào|đến|tới|sang)|(?<!\w)sang|nơi ở (?:hiện tại )?là)\s+$",
    re.IGNORECASE,
)
_JOB = re.compile(
    r"(?<!\w)([A-Za-z][A-Za-z0-9]*\s+(?:engineer|developer|scientist|analyst|manager))(?!\w)",
    re.IGNORECASE,
)
_TECH = ("Python", "AI", "MLOps", "RAG")


def _is_question(sentence: str) -> bool:
    low = sentence.casefold()
    return (
        sentence.rstrip().endswith("?")
        or any(h in low for h in _QUESTION_HINTS)
        or bool(_QUESTION_WORD.search(sentence))
    )


def _extract_name(sentence: str) -> str | None:
    """Lấy các từ viết hoa liên tiếp sau "tên (mình) là"."""

    match = re.search(r"tên\s+(?:mình\s+|tôi\s+|em\s+)?là\s+(.+)", sentence, re.IGNORECASE)
    if not match:
        return None
    words: list[str] = []
    for word in match.group(1).split():
        token = word.strip(".,;:!?()\"'")
        if not token or not token[0].isupper():
            break
        words.append(token)
        if token != word:  # gặp dấu câu => hết tên
            break
    return " ".join(words) or None


def _extract_location(sentence: str) -> str | None:
    text = normalize_text(sentence)
    current = None
    for loc, idx in find_known_locations(text):
        before = text[:idx]
        if _LOC_MARKER.search(before) and not _NEG_BEFORE.search(before):
            # Lấy địa danh hợp lệ CUỐI CÙNG: "lúc đầu ở Huế, nhưng giờ ở Đà Nẵng" => Đà Nẵng
            current = loc
    return current


def _extract_profession(sentence: str) -> str | None:
    for match in _JOB.finditer(sentence):
        if not _NEG_BEFORE.search(sentence[: match.start()]):
            return match.group(1)
    return None


def _style_tags(sentence: str) -> list[str]:
    low = sentence.casefold()
    tags: list[str] = []
    numbered = re.search(r"(\d+)\s*-?\s*bullet", low)
    if numbered:
        tags.append(f"{numbered.group(1)} bullet")
    elif "bullet" in low:
        tags.append("bullet")
    if "ngắn" in low or re.search(r"(?<!\w)gọn(?!\w)", low):
        tags.append("ngắn gọn")
    if "ví dụ" in low:
        tags.append("có ví dụ thực tế")
    if "trade-off" in low:
        tags.append("nêu trade-off")
    return tags


def extract_profile_updates(message: str) -> dict[str, str]:
    """Trích fact ổn định từ tin nhắn user.

    - Bỏ câu hỏi (kết thúc bằng "?" hoặc có từ hỏi như "là gì", "ở đâu", "hỏi").
    - Câu nhiễu (đùa, đi họp/công tác, "nếu...", "đừng lấy...") không được đổi nơi ở / nghề.
    - Đính chính: giá trị đứng sau "không còn", "chứ không"... bị bỏ qua; giá trị mới ghi đè.
    """

    facts: dict[str, str] = {}
    for sentence in split_sentences(message):
        if _is_question(sentence):
            continue
        low = sentence.casefold()
        noisy = any(h in low for h in _NOISE_HINTS) or low.startswith("nếu")

        name = _extract_name(sentence)
        if name:
            facts["name"] = name

        if not noisy:
            location = _extract_location(sentence)
            if location:
                facts["location"] = location
            profession = _extract_profession(sentence)
            if profession:
                facts["profession"] = profession

        if any(k in low for k in ("trả lời", "style", "giải thích")):
            tags = _style_tags(sentence)
            if tags:
                facts["response_style"] = _union_csv(facts.get("response_style", ""), ", ".join(tags))

        if "thích" in low or "quan tâm" in low:
            found = [t for t in _TECH if re.search(rf"(?<!\w){t}(?!\w)", sentence)]
            if found:
                facts["interests"] = _union_csv(facts.get("interests", ""), ", ".join(found))

        drink = re.search(
            r"(?:đồ uống yêu thích(?: của mình)? là|(?<!đồ )(?<!\w)uống)\s+(.+?)(?=\s+(?:như cũ|nhưng|mỗi|vì|để)(?!\w)|[,.;!]|$)",
            sentence,
            re.IGNORECASE,
        )
        if drink:
            facts["favorite_drink"] = drink.group(1).strip()

        food = re.search(r"món ăn yêu thích(?: của mình)? là\s+([^,.;!]+)", sentence, re.IGNORECASE)
        if food:
            facts["favorite_food"] = food.group(1).strip()

        pet = re.search(r"(?<!\w)nuôi\s+(?:một\s+)?(?:bé\s+|con\s+)?([^,.;!]+)", sentence, re.IGNORECASE)
        if pet:
            facts["pet"] = pet.group(1).strip()
    return facts


# ---------------------------------------------------------------------------
# Câu trả lời offline (dùng chung cho Baseline và Advanced)
# ---------------------------------------------------------------------------
SYSTEM_PROMPT = (
    "Bạn là trợ lý cá nhân. Trả lời ngắn gọn bằng tiếng Việt, "
    "dựa trên thông tin người dùng đã cung cấp và memory hiện có."
)

# Từ khoá trong câu hỏi -> field cần trả lời
_FIELD_KEYWORDS = {
    "name": ("tên", "là ai", "tóm tắt"),
    "location": ("ở đâu", "nơi ở", "đang sống", "còn ở", "sống ở"),
    "profession": ("nghề", "làm gì", "công việc", "là ai", "tóm tắt"),
    "response_style": ("style", "kiểu trả lời", "trả lời"),
    "interests": ("quan tâm", "là ai", "tóm tắt"),
    "favorite_drink": ("đồ uống", "uống"),
    "favorite_food": ("món ăn",),
    "pet": ("nuôi", "thú cưng"),
}


def is_question(message: str) -> bool:
    """True nếu tin nhắn có ít nhất một câu hỏi."""

    return any(_is_question(s) for s in split_sentences(message))


def answer_from_facts(facts: dict[str, str], question: str) -> str:
    """Trả lời câu hỏi một cách deterministic, chỉ dùng các fact được truyền vào."""

    low = normalize_text(question).casefold()
    wanted = [f for f, keys in _FIELD_KEYWORDS.items() if any(k in low for k in keys)]
    if not wanted:
        wanted = [f for f in PROFILE_FIELDS if f in facts]
    if not facts:
        return "Mình chưa có thông tin đó về bạn trong cuộc trò chuyện này."
    lines = []
    for key in wanted:
        label = PROFILE_FIELDS.get(key, key)
        lines.append(f"- {label}: {facts[key]}" if key in facts else f"- {label}: mình chưa biết")
    return "Theo những gì mình nhớ:\n" + "\n".join(lines)


# Yêu cầu nhắc lại dạng mệnh lệnh, không có dấu "?" ("Nhắc lại giúp mình...", "Tóm tắt ngắn về mình...").
_RECALL_REQUEST = ("nhắc lại", "tóm tắt", "kể lại", "cho mình biết")


def is_recall_request(message: str) -> bool:
    low = normalize_text(message).casefold()
    return is_question(message) or any(h in low for h in _RECALL_REQUEST)


def reply_text(facts: dict[str, str], message: str) -> str:
    """Câu hỏi / yêu cầu nhắc lại -> trả lời từ facts; câu kể -> xác nhận ngắn, deterministic."""

    if is_recall_request(message):
        return answer_from_facts(facts, message)
    return "Mình đã ghi nhận."


# ---------------------------------------------------------------------------
# Summary + compact memory
# ---------------------------------------------------------------------------
_SNIPPET_CHARS = 60


def _parse_summary(summary: str) -> tuple[dict[str, str], list[str]]:
    facts: dict[str, str] = {}
    notes: list[str] = []
    for line in (summary or "").splitlines():
        if line.startswith("Facts: "):
            for pair in line[len("Facts: "):].split("; "):
                if "=" in pair:
                    key, value = pair.split("=", 1)
                    facts[key.strip()] = value.strip()
        elif line.startswith("- "):
            notes.append(line[2:])
    return facts, notes


def summarize_messages(messages: list[dict[str, str]], max_items: int = 6) -> str:
    """Tóm tắt heuristic có kích thước bị chặn.

    - Message role="summary" là summary cũ: kế thừa toàn bộ Facts và ghi chú của nó.
    - Fact ổn định lấy từ tin nhắn user bằng `extract_profile_updates` (bản mới ghi đè bản cũ).
    - Ghi chú: mỗi message một snippet <= 60 ký tự, chỉ giữ `max_items` ghi chú gần nhất.
    """

    facts: dict[str, str] = {}
    notes: list[str] = []
    for message in messages:
        role = message.get("role", "")
        if role == "summary":
            old_facts, old_notes = _parse_summary(message.get("content", ""))
            facts = merge_facts(facts, old_facts)
            notes.extend(old_notes)
            continue
        content = normalize_text(message.get("content", ""))
        if not content:
            continue
        if role == "user":
            facts = merge_facts(facts, extract_profile_updates(content))
        snippet = content if len(content) <= _SNIPPET_CHARS else content[: _SNIPPET_CHARS - 1].rstrip() + "…"
        notes.append(f"{role}: {snippet}")

    lines: list[str] = []
    if facts:
        lines.append("Facts: " + "; ".join(f"{k}={v}" for k, v in facts.items()))
    lines += [f"- {note}" for note in notes[-max_items:]]
    return "\n".join(lines)


@dataclass
class CompactMemoryManager:
    """Giữ `keep_messages` tin gần nhất nguyên văn; khi tổng token (summary + messages)
    vượt `threshold_tokens` thì gộp phần cũ vào summary (kế thừa summary trước)
    và tăng bộ đếm compaction của thread đó."""

    threshold_tokens: int
    keep_messages: int
    state: dict[str, dict[str, object]] = field(default_factory=dict)

    def _thread(self, thread_id: str) -> dict[str, object]:
        return self.state.setdefault(thread_id, {"messages": [], "summary": "", "compactions": 0})

    @staticmethod
    def _total_tokens(thread: dict[str, object]) -> int:
        messages: list[dict[str, str]] = thread["messages"]  # type: ignore[assignment]
        return estimate_tokens(str(thread["summary"])) + sum(estimate_tokens(m["content"]) for m in messages)

    def append(self, thread_id: str, role: str, content: str) -> None:
        thread = self._thread(thread_id)
        messages: list[dict[str, str]] = thread["messages"]  # type: ignore[assignment]
        messages.append({"role": role, "content": content})

        keep = max(0, int(self.keep_messages))
        if self._total_tokens(thread) <= self.threshold_tokens or len(messages) <= keep:
            return  # threshold là ngưỡng kích hoạt; không có gì cũ để nén thì không nén
        cut = len(messages) - keep  # tránh bẫy messages[-0:] khi keep = 0
        old, recent = messages[:cut], messages[cut:]
        previous = [{"role": "summary", "content": str(thread["summary"])}] if thread["summary"] else []
        thread["summary"] = summarize_messages(previous + old)
        thread["messages"] = recent
        thread["compactions"] = int(thread["compactions"]) + 1  # chỉ tăng khi thực sự nén

    def context(self, thread_id: str) -> dict[str, object]:
        thread = self.state.get(thread_id) or {"messages": [], "summary": "", "compactions": 0}
        messages: list[dict[str, str]] = thread["messages"]  # type: ignore[assignment]
        return {
            "messages": [dict(m) for m in messages],
            "summary": str(thread["summary"]),
            "compactions": int(thread["compactions"]),
        }

    def compaction_count(self, thread_id: str) -> int:
        thread = self.state.get(thread_id)
        return int(thread["compactions"]) if thread else 0
