"""Application configuration.

Settings are resolved once from the environment (a local ``.env`` file is
honoured) and passed around as an immutable value object, so every module
sees the same configuration and nothing reads ``os.environ`` ad hoc.
"""

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_ROOT / "data"
RAW_DIR = DATA_DIR / "raw"
KNOWLEDGE_PATH = DATA_DIR / "gnani_knowledge.md"
MANIFEST_PATH = DATA_DIR / "scrape_manifest.json"


class ConfigError(RuntimeError):
    """Raised when required configuration is missing or invalid."""


@dataclass(frozen=True, slots=True)
class Settings:
    """Immutable runtime settings for the chatbot.

    When ``azure_endpoint`` is set the Azure OpenAI client is used and
    ``model`` names the Azure *deployment*; otherwise standard OpenAI.
    """

    api_key: str = field(repr=False)
    model: str = "gpt-4o-mini"
    azure_endpoint: str | None = None
    azure_api_version: str = "2025-01-01-preview"
    timeout_seconds: float = 30.0
    max_retries: int = 3
    max_history_turns: int = 8
    knowledge_path: Path = KNOWLEDGE_PATH

    @classmethod
    def from_env(cls) -> "Settings":
        """Build settings from environment variables (and ``.env``).

        Raises:
            ConfigError: if no usable API key is configured.
        """
        load_dotenv(PROJECT_ROOT / ".env")

        azure_endpoint = os.environ.get("AZURE_OPENAI_ENDPOINT", "").strip() or None
        api_key = (
            os.environ.get("AZURE_OPENAI_API_KEY", "").strip()
            if azure_endpoint
            else os.environ.get("OPENAI_API_KEY", "").strip()
        )
        if not api_key:
            needed = "AZURE_OPENAI_API_KEY" if azure_endpoint else "OPENAI_API_KEY"
            raise ConfigError(
                f"{needed} is not set. Copy .env.example to .env and "
                "add your key, or export it in the shell."
            )

        try:
            timeout = float(os.environ.get("OPENAI_TIMEOUT_SECONDS", "30"))
            history = int(os.environ.get("MAX_HISTORY_TURNS", "8"))
        except ValueError as exc:
            raise ConfigError(f"Invalid numeric setting: {exc}") from exc

        return cls(
            api_key=api_key,
            model=os.environ.get("OPENAI_MODEL", "gpt-4o-mini").strip(),
            azure_endpoint=azure_endpoint,
            azure_api_version=os.environ.get(
                "AZURE_OPENAI_API_VERSION", "2025-01-01-preview"
            ).strip(),
            timeout_seconds=timeout,
            max_history_turns=history,
        )
