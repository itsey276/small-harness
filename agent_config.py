"""LLM and agent configuration for the minimalist agent harness."""

from __future__ import annotations

import os
from dataclasses import dataclass
from openai import OpenAI

DEFAULT_MODEL = "nemotron-3-super-120b-a12b"
DEFAULT_BASE_URL = os.getenv("AGENT_BASE_URL", "https://api.ai.it.ufl.edu/v1")
DEFAULT_API_KEY_ENV = "UF_API_KEY"
DEFAULT_CONTEXT_WINDOW = 262_000
DEFAULT_COMPACTION_THRESHOLD = 0.8
DEFAULT_COMPACTION_KEEP_RECENT = 2
DEFAULT_INSTRUCTIONS = (
    "You are a helpful coding and general-purpose assistant. "
    "Use the available tools when needed to inspect or modify files, run commands, "
    "or look up information, then provide a clear and concise final answer."
)


@dataclass
class AgentConfig:
    """Configuration for the LLM client and agent loop."""

    model: str = DEFAULT_MODEL
    base_url: str = DEFAULT_BASE_URL
    api_key_env: str = DEFAULT_API_KEY_ENV
    api_key: str | None = None
    instructions: str = DEFAULT_INSTRUCTIONS
    max_steps: int = 20
    temperature: float | None = None
    context_window: int = DEFAULT_CONTEXT_WINDOW
    auto_compact: bool = True
    compaction_threshold: float = DEFAULT_COMPACTION_THRESHOLD
    compaction_keep_recent: int = DEFAULT_COMPACTION_KEEP_RECENT

    def resolve_api_key(self) -> str:
        """Return the configured API key or read it from the environment."""
        key = self.api_key or os.environ.get(self.api_key_env)
        if not key:
            raise ValueError(
                f"API key not found. Set the {self.api_key_env} environment "
                "variable or pass api_key to AgentConfig."
            )
        return key

    def create_client(self) -> OpenAI:
        """Create an OpenAI client configured for the target endpoint."""
        return OpenAI(
            api_key=self.resolve_api_key(),
            base_url=self.base_url,
        )


DEFAULT_CONFIG = AgentConfig()
