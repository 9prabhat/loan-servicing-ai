"""OpenAI Chat Completions with streamed function calls."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator

from ...config import Settings
from .base import ChatMessage, Event, Finished, LLMProvider, ProviderTurn, Started, TextDelta, ToolCall, ToolResultIn, ToolSpec, Usage, merge_roles

# reasoning_effort only for models that take it, defaulting to the
# lowest each accepts, because the hidden reasoning pass dominates turn latency; temperature only for models
# that are not reasoning models (they reject anything but their default), 0.3 by default.
REASONING_PREFIXES = ("o1", "o3", "o4", "gpt-5")
LOWEST_EFFORT = (("gpt-5.4", "none"), ("gpt-5-", "minimal"))
DEFAULT_TEMPERATURE = 0.3


def takes_reasoning_effort(model: str) -> bool:
    return not model.startswith("gpt-5-chat") and model.startswith(REASONING_PREFIXES)


def reasoning_effort(model: str, chosen: str | None) -> str | None:
    if not takes_reasoning_effort(model):
        return None
    if chosen and chosen != "automatic":
        return chosen
    if model == "gpt-5":
        return "minimal"
    return next((e for prefix, e in LOWEST_EFFORT if model.startswith(prefix)), "low")


class OpenAITurn(ProviderTurn):
    def __init__(self, client, *, model, system, context, history, tools, effort):
        self.client, self.model, self.effort = client, model, effort
        self.messages: list[dict] = [{"role": "system", "content": system + ("\n\n" + context if context else "")}]
        self.messages += [{"role": m.role, "content": m.text} for m in merge_roles(history)]
        self.tools = [{"type": "function", "function": {"name": t.name, "description": t.description,
                                                        "parameters": t.input_schema}} for t in tools]

    async def stream(self) -> AsyncIterator[Event]:
        kwargs: dict = {"model": self.model, "messages": self.messages, "stream": True,
                        "stream_options": {"include_usage": True}, "max_completion_tokens": 4096}
        if self.tools:
            kwargs["tools"] = self.tools
        effort = reasoning_effort(self.model, self.effort)
        if effort:
            kwargs["reasoning_effort"] = effort
        else:
            kwargs["temperature"] = DEFAULT_TEMPERATURE
        stream = await self.client.chat.completions.create(**kwargs)
        calls: dict[int, dict] = {}
        text, finish, usage, model = [], "stop", Usage(), self.model
        started = False
        async for chunk in stream:
            if not started:
                started = True
                model = chunk.model or model
                yield Started(model=model)
            if chunk.usage:
                cached = getattr(getattr(chunk.usage, "prompt_tokens_details", None), "cached_tokens", 0) or 0
                usage = Usage(chunk.usage.prompt_tokens, chunk.usage.completion_tokens, cached)
            for ch in chunk.choices:
                d = ch.delta
                if d.content:
                    text.append(d.content)
                    yield TextDelta(d.content)
                for tc in d.tool_calls or []:
                    slot = calls.setdefault(tc.index, {"id": "", "name": "", "args": ""})
                    slot["id"] = tc.id or slot["id"]
                    if tc.function:
                        slot["name"] = tc.function.name or slot["name"]
                        slot["args"] += tc.function.arguments or ""
                if ch.finish_reason:
                    finish = ch.finish_reason
        msg: dict = {"role": "assistant", "content": "".join(text) or None}
        if calls:
            msg["tool_calls"] = [{"id": c["id"], "type": "function", "function": {"name": c["name"], "arguments": c["args"] or "{}"}}
                                 for c in calls.values()]
        self.messages.append(msg)
        for c in calls.values():
            try:
                yield ToolCall(c["id"], c["name"], json.loads(c["args"] or "{}"))
            except json.JSONDecodeError:
                yield ToolCall(c["id"], c["name"], {}, "INVALID_JSON")
        yield Finished({"tool_calls": "tool_use", "length": "max_tokens", "content_filter": "refusal"}.get(finish, "end_turn"),
                       usage, model)

    def add_tool_results(self, results: list[ToolResultIn]) -> None:
        for r in results:
            self.messages.append({"role": "tool", "tool_call_id": r.call_id, "content": r.content})


class OpenAIProvider(LLMProvider):
    name, label = "openai", "OpenAI"

    def __init__(self, settings: Settings):
        self.settings, self._client = settings, None

    def available(self) -> bool:
        return bool(self.settings.openai_api_key)

    def models(self) -> list[str]:
        return [m.strip() for m in self.settings.openai_models.split(",") if m.strip()]

    @property
    def client(self):
        if self._client is None:
            from openai import AsyncOpenAI
            self._client = AsyncOpenAI(api_key=self.settings.openai_api_key, max_retries=1, timeout=30)
        return self._client

    def start(self, *, model, system, context, history, tools, effort) -> ProviderTurn:
        return OpenAITurn(self.client, model=model, system=system, context=context, history=history, tools=tools, effort=effort)

    async def complete_json(self, *, model, system, prompt, schema) -> dict:
        r = await self.client.chat.completions.create(
            model=model, messages=[{"role": "system", "content": system}, {"role": "user", "content": prompt}],
            response_format={"type": "json_schema", "json_schema": {"name": "insights", "schema": schema, "strict": True}},
            **({"reasoning_effort": reasoning_effort(model, None)} if takes_reasoning_effort(model) else {"temperature": 0.0}))
        return json.loads(r.choices[0].message.content)
