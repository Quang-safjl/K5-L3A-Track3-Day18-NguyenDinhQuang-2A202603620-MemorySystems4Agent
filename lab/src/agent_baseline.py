from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from config import LabConfig, load_config
from memory_store import SYSTEM_PROMPT, estimate_tokens, extract_profile_updates, merge_facts, reply_text
from model_provider import build_chat_model


@dataclass
class SessionState:
    messages: list[dict[str, str]] = field(default_factory=list)
    token_usage: int = 0
    prompt_tokens_processed: int = 0


class BaselineAgent:
    """Agent A: chỉ nhớ trong một thread (session).

    - Within-session memory only: toàn bộ lịch sử của thread được gửi lại mỗi lượt.
    - Không có `User.md`, không ghi gì xuống đĩa.
    - Sang thread mới thì quên hết vì `sessions` được tách theo `thread_id`.
    """

    def __init__(self, config: LabConfig | None = None, force_offline: bool = False) -> None:
        self.config = config or load_config()
        self.force_offline = force_offline
        self.sessions: dict[str, SessionState] = {}

        # (Tuỳ chọn, bonus) bật live mode khi config cho phép, ví dụ:
        # if not force_offline and self.config.live_mode:
        #     self.langchain_agent = self._maybe_build_langchain_agent()
        self.langchain_agent = None

    def reply(self, user_id: str, thread_id: str, message: str) -> dict[str, Any]:
        """Trả về dict có key `response` (str) cùng thông tin đếm token.

        Chưa làm live mode (bonus), nên luôn đi nhánh offline deterministic.
        """

        return self._reply_offline(thread_id, message)

    def token_usage(self, thread_id: str) -> int:
        session = self.sessions.get(thread_id)
        return session.token_usage if session else 0

    def prompt_token_usage(self, thread_id: str) -> int:
        session = self.sessions.get(thread_id)
        return session.prompt_tokens_processed if session else 0

    def compaction_count(self, thread_id: str) -> int:
        # Baseline has no compact memory.
        return 0

    def memory_file_size(self, user_id: str) -> int:
        # Baseline has no persistent memory file, so memory growth is always 0.
        return 0

    def _reply_offline(self, thread_id: str, message: str) -> dict[str, Any]:
        session = self.sessions.setdefault(thread_id, SessionState())

        # 1. Lưu tin nhắn user vào lịch sử của thread này.
        session.messages.append({"role": "user", "content": message})

        # 2. Prompt lượt này = system prompt + TOÀN BỘ lịch sử thread (đã gồm tin hiện tại).
        prompt_tokens = estimate_tokens(SYSTEM_PROMPT) + sum(
            estimate_tokens(m["content"]) for m in session.messages
        )

        # 3. "Nhớ" chỉ bằng cách đọc lại tin nhắn user trong CHÍNH thread này (không có User.md).
        facts: dict[str, str] = {}
        for m in session.messages:
            if m["role"] == "user":
                facts = merge_facts(facts, extract_profile_updates(m["content"]))
        response = reply_text(facts, message)

        # 4. Lưu câu trả lời và cập nhật bộ đếm.
        session.messages.append({"role": "assistant", "content": response})
        session.prompt_tokens_processed += prompt_tokens
        session.token_usage += estimate_tokens(message) + estimate_tokens(response)
        return {"response": response, "prompt_tokens": prompt_tokens, "mode": "offline"}

    def _maybe_build_langchain_agent(self):
        """TUỲ CHỌN (bonus live mode) — bỏ qua được nếu chỉ làm offline.

        Optionally wire `create_agent` + `InMemorySaver` here.

        Use `build_chat_model(self.config.model)` so the baseline can run with any supported provider.
        """

        raise NotImplementedError
