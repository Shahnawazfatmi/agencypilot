"""OpenAI provider (Responses API). Used only to WRITE text from numbers computed in code.

Returns None on any failure so callers fall back to template text.
"""
import logging

import openai

from app.core.config import get_settings

log = logging.getLogger(__name__)

_client: openai.OpenAI | None = None


def _get_client() -> openai.OpenAI:
    global _client
    if _client is None:
        key = get_settings().openai_api_key
        if not key:
            raise openai.OpenAIError("OPENAI_API_KEY is not set")
        _client = openai.OpenAI(api_key=key, max_retries=1)  # 1 retry max: keep calls (and cost) low
    return _client


def write_text(system: str, prompt: str, *, max_tokens: int = 4000) -> str | None:
    s = get_settings()
    try:
        response = _get_client().responses.create(
            model=s.openai_model,
            instructions=system,
            input=prompt,
            max_output_tokens=max_tokens,  # includes reasoning tokens
            reasoning={"effort": s.openai_reasoning_effort},
            store=False,  # don't keep our data on OpenAI's side
        )
    except openai.AuthenticationError:
        log.warning("OpenAI: invalid API key; using template text")
        return None
    except openai.RateLimitError:
        log.warning("OpenAI: rate limited or out of quota; using template text")
        return None
    except openai.BadRequestError as exc:
        log.warning("OpenAI rejected the request (%s); using template text", exc.message)
        return None
    except openai.APIStatusError as exc:
        log.warning("OpenAI API error %s; using template text", exc.status_code)
        return None
    except openai.APIConnectionError:
        log.warning("OpenAI: network error; using template text")
        return None
    except openai.OpenAIError as exc:
        log.warning("OpenAI unavailable (%s); using template text", exc)
        return None

    if response.status != "completed":
        reason = getattr(response.incomplete_details, "reason", None)
        log.warning("OpenAI response %s (%s); using template text", response.status, reason)
        return None
    text = (response.output_text or "").strip()
    if response.usage:
        log.info("OpenAI usage: %s in / %s out tokens", response.usage.input_tokens, response.usage.output_tokens)
    return text or None
