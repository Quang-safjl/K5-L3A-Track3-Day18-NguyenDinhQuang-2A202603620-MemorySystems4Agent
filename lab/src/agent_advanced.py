from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from config import LabConfig, load_config
from memory_store import (
    SYSTEM_PROMPT,
    CompactMemoryManager,
    UserProfileStore,
    estimate_tokens,
    extract_profile_updates,
    reply_text,
)
from model_provider import build_chat_model


@dataclass
class AgentContext:
    user_id: str
    memory_path: str


class AdvancedAgent:
    """Agent B / Advanced Agent với 3 lớp memory:

    1. Within-session memory: `CompactMemoryManager` giữ các tin gần nhất của từng thread.
    2. Persistent `User.md`: fact ổn định của từng user, đọc lại được sau khi tạo instance mới.
    3. Compact memory: thread dài thì phần cũ được nén vào summary => prompt không phình mãi.
    """

    def __init__(self, config: LabConfig | None = None, force_offline: bool = False) -> None:
        self.config = config or load_config()
        self.force_offline = force_offline
        self.profile_store = UserProfileStore(self.config.state_dir / "profiles")
        self.compact_memory = CompactMemoryManager(
            threshold_tokens=self.config.compact_threshold_tokens,
            keep_messages=self.config.compact_keep_messages,
        )
        self.thread_tokens: dict[str, int] = {}
        self.thread_prompt_tokens: dict[str, int] = {}

        # (Tuỳ chọn, bonus) bật live mode khi config cho phép, ví dụ:
        # if not force_offline and self.config.live_mode:
        #     self.langchain_agent = self._maybe_build_langchain_agent()
        self.langchain_agent = None

    def reply(self, user_id: str, thread_id: str, message: str) -> dict[str, Any]:
        """Trả về dict có key `response` (str) cùng thông tin đếm token.

        Chưa làm live mode (bonus), nên luôn đi nhánh offline deterministic.
        """

        return self._reply_offline(user_id, thread_id, message)

    def token_usage(self, thread_id: str) -> int:
        return self.thread_tokens.get(thread_id, 0)

    def prompt_token_usage(self, thread_id: str) -> int:
        return self.thread_prompt_tokens.get(thread_id, 0)

    def memory_file_size(self, user_id: str) -> int:
        return self.profile_store.file_size(user_id)

    def compaction_count(self, thread_id: str) -> int:
        return self.compact_memory.compaction_count(thread_id)

    def _reply_offline(self, user_id: str, thread_id: str, message: str) -> dict[str, Any]:
        # 1-2. Trích fact ổn định và lưu vào User.md (chỉ ghi khi có thay đổi).
        updates = extract_profile_updates(message)
        if updates:
            self.profile_store.upsert_facts(user_id, updates)

        # 3. Đưa tin nhắn vào compact memory của thread (tự nén khi vượt ngưỡng).
        self.compact_memory.append(thread_id, "user", message)

        # 4. Đo ngữ cảnh thực sự gửi đi ở lượt này.
        prompt_tokens = self._estimate_prompt_context_tokens(user_id, thread_id)

        # 5. Trả lời từ memory bền vững (User.md).
        response = self._offline_response(user_id, thread_id, message)

        # 6. Lưu câu trả lời và cập nhật bộ đếm.
        self.compact_memory.append(thread_id, "assistant", response)
        self.thread_prompt_tokens[thread_id] = self.thread_prompt_tokens.get(thread_id, 0) + prompt_tokens
        self.thread_tokens[thread_id] = (
            self.thread_tokens.get(thread_id, 0) + estimate_tokens(message) + estimate_tokens(response)
        )
        return {"response": response, "prompt_tokens": prompt_tokens, "mode": "offline"}

    def _estimate_prompt_context_tokens(self, user_id: str, thread_id: str) -> int:
        """Prompt = system + User.md + compact summary + các tin được giữ lại (gồm tin hiện tại).

        Mỗi phần chỉ được tính một lần trong một lượt.
        """

        context = self.compact_memory.context(thread_id)
        messages: list[dict[str, str]] = context["messages"]  # type: ignore[assignment]
        return (
            estimate_tokens(SYSTEM_PROMPT)
            + estimate_tokens(self.profile_store.read_text(user_id))
            + estimate_tokens(str(context["summary"]))
            + sum(estimate_tokens(m["content"]) for m in messages)
        )

    def _offline_response(self, user_id: str, thread_id: str, message: str) -> str:
        """Trả lời deterministic bằng fact đọc lại từ file User.md (không dùng dict trong RAM),
        nên instance mới hoặc thread mới vẫn nhớ, và chỉ thấy profile của đúng user này."""

        facts = self.profile_store.facts(user_id)
        return reply_text(facts, message)

    def _maybe_build_langchain_agent(self):
        """TUỲ CHỌN (bonus live mode) — bỏ qua được nếu chỉ làm offline.

        Wire a live agent with tools and compact middleware.

        High-level design:
        - `build_chat_model(self.config.model)` for the selected provider
        - `InMemorySaver` for short-term thread state
        - tool to read `User.md`
        - tool to write/edit `User.md`
        - dynamic prompt that injects profile memory
        - summarization middleware for long threads
        """

        raise NotImplementedError
