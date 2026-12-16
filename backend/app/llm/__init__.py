"""AI text writer with a pluggable provider (LLM_PROVIDER=openai | anthropic).

The rest of the app only calls write_text(). Numbers always come from code; the AI only writes.
Returns None when AI is disabled or fails, so callers always use template text as a fallback.
"""
from app.core.config import get_settings


def write_text(system: str, prompt: str, *, max_tokens: int = 4000) -> str | None:
    s = get_settings()
    if not s.llm_enabled:
        return None
    if s.llm_provider == "anthropic":
        from app.llm import anthropic_provider

        return anthropic_provider.write_text(system, prompt, max_tokens=max_tokens)
    from app.llm import openai_provider

    return openai_provider.write_text(system, prompt, max_tokens=max_tokens)
