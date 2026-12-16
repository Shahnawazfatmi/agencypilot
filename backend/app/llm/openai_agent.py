"""A small tool-using agent loop on the OpenAI Responses API.

The AI decides which tool to call next; our code runs the tool and sends the result back.
The loop ends when the AI calls the final tool (its answer). Hard limits keep cost bounded:
  * at most `max_steps` AI calls; on the last one the AI is forced to give its answer
  * once `max_input_tokens` have been used, the next call is also forced to answer
Stateless: store=False, so OpenAI keeps nothing. Reasoning is passed back encrypted.
"""
import json
import logging
from dataclasses import dataclass, field
from typing import Any, Callable

import openai

from app.core.config import get_settings

log = logging.getLogger(__name__)

PREVIEW_CHARS = 4000  # how much of each tool result is kept in the saved trace (shown on the dashboard)


@dataclass
class AgentResult:
    answer: dict | None = None  # arguments of the final tool call
    steps: list[dict] = field(default_factory=list)
    llm_calls: int = 0
    tool_calls: int = 0
    input_tokens: int = 0
    cached_input_tokens: int = 0
    output_tokens: int = 0
    model: str = ""
    error: str | None = None


def function_tool(name: str, description: str, properties: dict, required: list[str] | None = None) -> dict:
    """A strict function tool: every property is required and no extra keys are allowed."""
    return {
        "type": "function",
        "name": name,
        "description": description,
        "strict": True,
        "parameters": {
            "type": "object",
            "properties": properties,
            "required": required if required is not None else list(properties),
            "additionalProperties": False,
        },
    }


def _compact(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str)


def run_tool_agent(
    *,
    system: str,
    user: str,
    tools: list[dict],
    execute: Callable[[str, dict], Any],
    final_tool: str,
    max_steps: int,
    max_input_tokens: int,
    reasoning_effort: str,
    max_output_tokens: int = 6000,
    client: openai.OpenAI | None = None,
) -> AgentResult:
    s = get_settings()
    res = AgentResult(model=s.openai_model)
    try:
        if client is None:
            from app.llm.openai_provider import _get_client

            client = _get_client()
    except openai.OpenAIError as exc:
        res.error = f"AI unavailable: {exc}"
        return res

    items: list[Any] = [{"role": "user", "content": user}]
    for step in range(1, max_steps + 1):
        must_answer = step == max_steps or res.input_tokens >= max_input_tokens
        try:
            response = client.responses.create(
                model=s.openai_model,
                instructions=system,
                input=items,
                tools=tools,
                tool_choice={"type": "function", "name": final_tool} if must_answer else "required",
                reasoning={"effort": reasoning_effort},
                max_output_tokens=max_output_tokens,
                store=False,
                include=["reasoning.encrypted_content"],  # carry reasoning between calls without storing it
                prompt_cache_key="agencypilot-investigator",
            )
        except openai.AuthenticationError:
            res.error = "AI provider rejected the API key"
            return res
        except openai.RateLimitError:
            res.error = "AI provider rate limit or quota reached"
            return res
        except openai.BadRequestError as exc:
            res.error = f"AI provider rejected the request: {exc.message}"
            return res
        except openai.APIStatusError as exc:
            res.error = f"AI provider error {exc.status_code}"
            return res
        except openai.APIConnectionError:
            res.error = "Network error reaching the AI provider"
            return res

        res.llm_calls += 1
        if response.usage:
            res.input_tokens += response.usage.input_tokens
            res.output_tokens += response.usage.output_tokens
            details = getattr(response.usage, "input_tokens_details", None)
            res.cached_input_tokens += getattr(details, "cached_tokens", 0) or 0
        if response.status != "completed":
            reason = getattr(response.incomplete_details, "reason", None)
            res.error = f"AI response {response.status} ({reason})"
            return res

        calls = [o for o in response.output if o.type == "function_call"]
        if not calls:
            res.error = "AI replied without using a tool"
            return res
        # Send everything back next round (reasoning + calls), then the tool results.
        items.extend(o.model_dump(exclude_none=True, by_alias=True) for o in response.output)
        for call in calls:
            try:
                args = json.loads(call.arguments or "{}")
            except json.JSONDecodeError:
                args = None
            if call.name == final_tool:
                if not isinstance(args, dict):
                    res.error = "AI gave an unreadable final answer"
                    return res
                res.answer = args
                res.steps.append({"step": step, "tool": final_tool, "args": args})
                return res
            res.tool_calls += 1
            if not isinstance(args, dict):
                output: Any = {"error": "Arguments were not valid JSON"}
            else:
                try:
                    output = execute(call.name, args)
                except Exception as exc:  # a broken tool must not crash the agent; tell the AI instead
                    log.exception("Investigator tool %s failed", call.name)
                    output = {"error": f"Tool failed: {type(exc).__name__}"}
            text = _compact(output)
            res.steps.append({"step": step, "tool": call.name, "args": args, "result": text[:PREVIEW_CHARS],
                              "truncated": len(text) > PREVIEW_CHARS})
            items.append({"type": "function_call_output", "call_id": call.call_id, "output": text})
    res.error = "AI did not give a diagnosis within the step limit"
    return res
