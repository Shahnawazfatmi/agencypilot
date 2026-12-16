"""Claude wrapper. Used only to WRITE explanations from numbers computed in code.

Returns None when AI is disabled, not configured or fails, so callers always have a
template fallback and the product keeps working without an API key.
"""
import logging

import anthropic

from app.core.config import get_settings

log = logging.getLogger(__name__)

_client: anthropic.Anthropic | None = None


def _get_client() -> anthropic.Anthropic:
    global _client
    if _client is None:
        # Resolves ANTHROPIC_API_KEY (or an `ant auth login` profile) from the environment.
        _client = anthropic.Anthropic()
    return _client


def write_text(system: str, prompt: str, *, max_tokens: int = 16000) -> str | None:
    s = get_settings()
    if not s.llm_enabled:
        return None
    try:
        response = _get_client().beta.messages.create(
            model=s.anthropic_model,
            max_tokens=max_tokens,
            system=system,
            messages=[{"role": "user", "content": prompt}],
            output_config={"effort": "medium"},
            # If the model declines for policy reasons, the API retries on its default fallback model.
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
    except anthropic.AuthenticationError:
        log.warning("Claude: no valid credentials (set ANTHROPIC_API_KEY); using template text")
        return None
    except anthropic.RateLimitError:
        log.warning("Claude: rate limited after retries; using template text")
        return None
    except anthropic.APIStatusError as exc:
        log.warning("Claude API error %s: %s", exc.status_code, exc.message)
        return None
    except anthropic.APIConnectionError:
        log.warning("Claude: network error; using template text")
        return None
    except anthropic.AnthropicError as exc:
        log.warning("Claude unavailable (%s); using template text", exc)
        return None
    except TypeError as exc:
        # The SDK raises TypeError when no credentials can be resolved at all.
        if "authentication" not in str(exc).lower():
            raise
        log.warning("Claude: no credentials configured (set ANTHROPIC_API_KEY); using template text")
        return None

    if response.stop_reason == "refusal":
        log.warning("Claude declined the request; using template text")
        return None
    text = "".join(block.text for block in response.content if block.type == "text").strip()
    return text or None
