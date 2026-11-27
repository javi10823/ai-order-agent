"""TEST / DEMO MODE ONLY: an Agents SDK `Model` that answers with a scripted LangChain-style fake.

The repo's scripted fakes (tests/fakes.py, app/llm_fake.py) expose `with_structured_output` and `bind_tools`.
This bridge lets the SDK engine run the same scripted cases, so both engines are tested against identical inputs.
It never talks to a network and is never used with a real model.
"""
from __future__ import annotations

import json
from typing import Any

from agents.items import ModelResponse
from agents.models.interface import Model
from agents.usage import Usage
from openai.types.responses import ResponseFunctionToolCall, ResponseOutputMessage, ResponseOutputText


def _text(content: Any) -> str:
    if isinstance(content, str):
        return content
    return "".join(p.get("text", "") for p in content if isinstance(p, dict))


def _usage(msg: Any) -> Usage:
    u = getattr(msg, "usage_metadata", None) or {}
    return Usage(
        requests=1,
        input_tokens=u.get("input_tokens", 0) or 0,
        output_tokens=u.get("output_tokens", 0) or 0,
        total_tokens=(u.get("input_tokens", 0) or 0) + (u.get("output_tokens", 0) or 0),
    )


def _message(text: str, n: int) -> ResponseOutputMessage:
    return ResponseOutputMessage(
        id=f"msg_fake_{n}",
        role="assistant",
        status="completed",
        type="message",
        content=[ResponseOutputText(annotations=[], text=text, type="output_text")],
    )


class BridgeModel(Model):
    def __init__(self, fake: Any) -> None:
        self.fake = fake
        self._n = 0

    # -- SDK items -> LangChain messages (imported lazily: only test/demo mode needs LangChain)
    @staticmethod
    def _messages(system: str | None, input: Any) -> list[Any]:
        from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage  # noqa: PLC0415

        msgs: list[Any] = [SystemMessage(system or "")]
        if isinstance(input, str):
            return [*msgs, HumanMessage(input)]
        for it in input:
            kind = it.get("type")
            if kind == "function_call":
                msgs.append(
                    AIMessage(
                        content="",
                        tool_calls=[{"name": it["name"], "args": json.loads(it["arguments"] or "{}"), "id": it["call_id"], "type": "tool_call"}],
                    )
                )
            elif kind == "function_call_output":
                out = it["output"] if isinstance(it["output"], str) else _text(it["output"])
                msgs.append(ToolMessage(out, tool_call_id=it["call_id"], status="error" if out.startswith("error:") else "success"))
            elif it.get("role") == "assistant":
                msgs.append(AIMessage(_text(it.get("content", ""))))
            else:
                msgs.append(HumanMessage(_text(it.get("content", ""))))
        return msgs

    async def get_response(self, system_instructions, input, model_settings, tools, output_schema, handoffs, tracing, **_: Any) -> ModelResponse:  # type: ignore[override]
        self._n += 1
        msgs = self._messages(system_instructions, input)
        if output_schema is not None:  # extraction (structured output)
            out = self.fake.with_structured_output(None).invoke(msgs)
            raw = out.get("raw") if isinstance(out, dict) else None
            parsed = out.get("parsed") if isinstance(out, dict) else out
            text = parsed.model_dump_json() if parsed is not None and out.get("parsing_error") is None else "not valid json"
            return ModelResponse(output=[_message(text, self._n)], usage=_usage(raw), response_id=None)
        ai = self.fake.bind_tools(tools).invoke(msgs)  # resolution (tool calling)
        calls = getattr(ai, "tool_calls", None) or []
        if calls:
            output: list[Any] = [
                ResponseFunctionToolCall(
                    id=f"fc_{c['id']}", call_id=c["id"], name=c["name"], arguments=json.dumps(c["args"], ensure_ascii=False), type="function_call", status="completed"
                )
                for c in calls
            ]
        else:
            output = [_message(str(ai.content) or "done", self._n)]
        return ModelResponse(output=output, usage=_usage(ai), response_id=None)

    def stream_response(self, *a: Any, **k: Any):  # pragma: no cover - never streamed
        raise NotImplementedError("BridgeModel does not stream")
