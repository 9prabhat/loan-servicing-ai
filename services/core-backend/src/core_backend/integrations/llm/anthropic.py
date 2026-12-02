"""Anthropic Messages API (and Claude in Amazon Bedrock through the Mantle client).

- Streaming via `client.beta.messages.stream`, tools with `eager_input_streaming`.
- Effort per channel through `output_config.effort` (thinking is adaptive by default on current models).
- Server-side fallbacks (`fallbacks="default"`, beta `server-side-fallback-2026-07-01`) on the Claude API;
  Bedrock does not offer them.
- Prompt caching: tools + the stable system block are the cached prefix; per-conversation context follows.
- Within a turn the conversation is append-only, and each assistant message is appended exactly as
  returned (thinking blocks included), except the documented fallback-boundary rule.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator

from ...config import Settings
from .base import ChatMessage, Event, Finished, LLMProvider, ProviderTurn, Started, TextDelta, ToolCall, ToolResultIn, ToolSpec, Usage, merge_roles

FALLBACK_BETA = "server-side-fallback-2026-07-01"
DROP_BEFORE_FALLBACK = {"thinking", "redacted_thinking", "tool_use", "server_tool_use"}


def _after_fallback_boundary(content: list) -> list:
    """After a mid-output fallback, blocks of these types before the last `fallback` block are not echoed;
    the `fallback` block itself stays where it appeared."""
    idx = max((i for i, b in enumerate(content) if getattr(b, "type", None) == "fallback"), default=-1)
    if idx < 0:
        return list(content)
    return [b for i, b in enumerate(content) if i >= idx or getattr(b, "type", None) not in DROP_BEFORE_FALLBACK]


class AnthropicTurn(ProviderTurn):
    def __init__(self, client, *, model: str, system: str, context: str, history: list[ChatMessage],
                 tools: list[ToolSpec], effort: str | None, fallbacks: bool):
        self.client, self.model, self.effort, self.fallbacks = client, model, effort, fallbacks
        self.system = [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}]
        if context:
            self.system.append({"type": "text", "text": context})
        self.tools = [{"name": t.name, "description": t.description, "input_schema": t.input_schema,
                       "eager_input_streaming": True} for t in tools]
        if self.tools:
            self.tools[-1]["cache_control"] = {"type": "ephemeral"}
        self.messages: list[dict] = [{"role": m.role, "content": m.text} for m in merge_roles(history)]

    async def stream(self) -> AsyncIterator[Event]:
        kwargs: dict = {"model": self.model, "max_tokens": 4096, "system": self.system, "messages": self.messages}
        if self.tools:
            kwargs["tools"] = self.tools
        if self.effort:
            kwargs["output_config"] = {"effort": self.effort}
        if self.fallbacks:
            kwargs |= {"betas": [FALLBACK_BETA], "fallbacks": "default"}
        async with self.client.beta.messages.stream(**kwargs) as s:
            async for ev in s:
                if ev.type == "message_start":
                    yield Started(model=ev.message.model)
                elif ev.type == "text":
                    yield TextDelta(ev.text)
            final = await s.get_final_message()
        content = _after_fallback_boundary(final.content)
        self.messages.append({"role": "assistant", "content": content})
        if final.stop_reason != "refusal" and final.stop_reason != "max_tokens":
            for b in content:
                if b.type == "tool_use":
                    ok = isinstance(b.input, dict)
                    yield ToolCall(b.id, b.name, b.input if ok else {}, None if ok else "INVALID_JSON")
        u = final.usage
        yield Finished(final.stop_reason or "end_turn", Usage(u.input_tokens or 0, u.output_tokens or 0,
                                                             getattr(u, "cache_read_input_tokens", 0) or 0), final.model)

    def add_tool_results(self, results: list[ToolResultIn]) -> None:
        self.messages.append({"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": r.call_id, "content": r.content, "is_error": r.is_error} for r in results]})


class AnthropicProvider(LLMProvider):
    name, label = "anthropic", "Anthropic (Claude API)"

    def __init__(self, settings: Settings):
        self.settings = settings
        self._client = None

    def available(self) -> bool:
        return bool(self.settings.anthropic_api_key)

    def models(self) -> list[str]:
        return [m.strip() for m in self.settings.anthropic_models.split(",") if m.strip()]

    @property
    def client(self):
        if self._client is None:
            from anthropic import AsyncAnthropic
            self._client = AsyncAnthropic(api_key=self.settings.anthropic_api_key, max_retries=1, timeout=30)
        return self._client

    def start(self, *, model, system, context, history, tools, effort) -> ProviderTurn:
        return AnthropicTurn(self.client, model=model, system=system, context=context, history=history, tools=tools,
                             effort=effort, fallbacks=True)

    async def complete_json(self, *, model, system, prompt, schema) -> dict:
        r = await self.client.messages.create(
            model=model, max_tokens=2048, system=system, messages=[{"role": "user", "content": prompt}],
            output_config={"effort": "low", "format": {"type": "json_schema", "schema": schema}})
        text = "".join(b.text for b in r.content if b.type == "text")
        return json.loads(text)


class BedrockProvider(AnthropicProvider):
    name, label = "bedrock", "Claude in Amazon Bedrock"

    def available(self) -> bool:
        s = self.settings
        return bool(s.aws_region and s.aws_access_key_id and s.aws_secret_access_key)

    def models(self) -> list[str]:
        return [m.strip() for m in self.settings.bedrock_models.split(",") if m.strip()]

    @property
    def client(self):
        if self._client is None:
            from anthropic.lib.bedrock import AsyncAnthropicBedrockMantle
            s = self.settings
            self._client = AsyncAnthropicBedrockMantle(aws_region=s.aws_region, aws_access_key=s.aws_access_key_id,
                                                       aws_secret_key=s.aws_secret_access_key, max_retries=1, timeout=30)
        return self._client

    def start(self, *, model, system, context, history, tools, effort) -> ProviderTurn:
        return AnthropicTurn(self.client, model=model, system=system, context=context, history=history, tools=tools,
                             effort=effort, fallbacks=False)   # server-side fallbacks are not offered on Bedrock
