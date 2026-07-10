"""Phase 2: the Gnani chatbot backed by OpenAI chat completions.

Caching strategy: OpenAI automatically caches the longest static prefix of
prompts >= 1024 tokens. The system prompt (instructions + full knowledge
base) is built once and sent unchanged on every request, so after the first
call the bulk of each prompt is served from cache — faster and cheaper.
Conversation history is trimmed from the *oldest* turns only, which never
disturbs that cached prefix.
"""

import logging
import time
from dataclasses import dataclass

from openai import (
    APIConnectionError,
    APIError,
    APITimeoutError,
    AzureOpenAI,
    OpenAI,
    RateLimitError,
)

from .config import Settings
from .prompts import build_system_prompt

logger = logging.getLogger(__name__)


class ChatbotError(RuntimeError):
    """Raised when a reply cannot be produced after client-side retries."""


@dataclass(frozen=True, slots=True)
class ChatReply:
    """One assistant reply plus the telemetry needed to observe caching."""

    text: str
    prompt_tokens: int
    cached_tokens: int
    completion_tokens: int
    latency_seconds: float


class GnaniChatbot:
    """Stateful conversation with the Gnani Assist persona.

    The instance owns an :class:`openai.OpenAI` client (which manages its
    own connection pool and retry policy) and the running message history.
    Use :meth:`close` or a ``with`` block to release network resources.
    """

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._system_prompt = build_system_prompt(settings.knowledge_path)
        if settings.azure_endpoint:
            self._client: OpenAI = AzureOpenAI(
                api_key=settings.api_key,
                azure_endpoint=settings.azure_endpoint,
                api_version=settings.azure_api_version,
                timeout=settings.timeout_seconds,
                max_retries=settings.max_retries,
            )
        else:
            self._client = OpenAI(
                api_key=settings.api_key,
                timeout=settings.timeout_seconds,
                max_retries=settings.max_retries,
            )
        self._history: list[dict[str, str]] = []

    def __enter__(self) -> "GnaniChatbot":
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def close(self) -> None:
        """Release the underlying HTTP connection pool."""
        self._client.close()

    def reset(self) -> None:
        """Forget the conversation history (the system prompt is kept)."""
        self._history.clear()

    @property
    def system_prompt_chars(self) -> int:
        return len(self._system_prompt)

    def _trim_history(self) -> None:
        """Keep only the most recent turns so requests stay bounded.

        Trimming drops whole user/assistant pairs from the front of the
        history; the system prompt prefix is untouched, preserving cache hits.
        """
        max_messages = self._settings.max_history_turns * 2
        if len(self._history) > max_messages:
            del self._history[: len(self._history) - max_messages]

    def ask(self, user_message: str) -> ChatReply:
        """Send one user message and return the assistant's reply.

        Raises:
            ValueError: if ``user_message`` is empty.
            ChatbotError: if the API cannot be reached after retries.
        """
        user_message = user_message.strip()
        if not user_message:
            raise ValueError("user_message must not be empty")

        messages = [
            {"role": "system", "content": self._system_prompt},
            *self._history,
            {"role": "user", "content": user_message},
        ]

        started = time.perf_counter()
        try:
            response = self._client.chat.completions.create(
                model=self._settings.model,
                messages=messages,
                temperature=0.2,
                max_tokens=600,
            )
        except (APITimeoutError, APIConnectionError, RateLimitError, APIError) as exc:
            logger.error("OpenAI request failed: %s", exc)
            raise ChatbotError(f"Could not get a reply from OpenAI: {exc}") from exc
        latency = time.perf_counter() - started

        choice = response.choices[0]
        text = (choice.message.content or "").strip()
        if not text:
            raise ChatbotError("OpenAI returned an empty reply")

        # Only commit the turn to history once we have a valid reply.
        self._history.append({"role": "user", "content": user_message})
        self._history.append({"role": "assistant", "content": text})
        self._trim_history()

        usage = response.usage
        cached = 0
        if usage is not None and usage.prompt_tokens_details is not None:
            cached = usage.prompt_tokens_details.cached_tokens or 0

        return ChatReply(
            text=text,
            prompt_tokens=usage.prompt_tokens if usage else 0,
            cached_tokens=cached,
            completion_tokens=usage.completion_tokens if usage else 0,
            latency_seconds=latency,
        )
