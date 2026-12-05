"""One place for every agent's model. Each agent MUST use its own entry.

Override any entry with env vars, e.g. CRITIC_PROVIDER=groq, CRITIC_MODEL=...
Note: Gemini returns message content as a list of parts; anywhere plain text is
needed use `response.text` (never assume `.content` is a string). Agents should
use `model.with_structured_output(<Schema>)`.
"""
from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[1] / ".env")
load_dotenv()

DEFAULTS = {
    "scout":     {"provider": "google_genai", "model": "gemini-3.5-flash-lite"},
    "tactician": {"provider": "google_genai", "model": "gemini-3.5-flash-lite"},
    "critic":    {"provider": "groq",         "model": "openai/gpt-oss-120b"},  # different provider from tactician
    "economy":   {"provider": "groq",         "model": "openai/gpt-oss-20b"},
    "chief":     {"provider": "google_genai", "model": "gemini-3.5-flash-lite"},
}

SKILLS_DIR = Path(__file__).parent / "skills"


def agent_models() -> dict[str, dict[str, str]]:
    out = {}
    for name, d in DEFAULTS.items():
        out[name] = {
            "provider": os.getenv(f"{name.upper()}_PROVIDER", d["provider"]),
            "model": os.getenv(f"{name.upper()}_MODEL", d["model"]),
        }
    return out


AGENT_MODELS = agent_models()


def skill(agent: str) -> str:
    """The agent's system prompt."""
    return (SKILLS_DIR / f"{agent}.md").read_text(encoding="utf-8")


@lru_cache(maxsize=None)
def get_model(agent: str, temperature: float = 0.2):
    """Chat model for one agent. Requires langchain + the provider package."""
    from langchain.chat_models import init_chat_model  # imported lazily

    cfg = AGENT_MODELS[agent]
    return init_chat_model(cfg["model"], model_provider=cfg["provider"], temperature=temperature)
