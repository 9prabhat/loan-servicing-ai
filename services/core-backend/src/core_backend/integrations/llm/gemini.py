"""Google Gemini through google-genai, with streamed function calls. Model content is appended as
returned (thought signatures included) and function responses follow it."""

from __future__ import annotations

import json
import uuid
from collections.abc import AsyncIterator

from ...config import Settings
from .base import ChatMessage, Event, Finished, LLMProvider, ProviderTurn, Started, TextDelta, ToolCall, ToolResultIn, ToolSpec, Usage, merge_roles


class GeminiTurn(ProviderTurn):
    def __init__(self, client, *, model, system, context, history, tools):
        from google.genai import types
        self.t, self.client, self.model = types, client, model
        self.contents = [types.Content(role="user" if m.role == "user" else "model", parts=[types.Part(text=m.text)])
                         for m in merge_roles(history)]
        decls = [types.FunctionDeclaration(name=t.name, description=t.description, parameters_json_schema=t.input_schema)
                 for t in tools]
        self.config = types.GenerateContentConfig(
            system_instruction=system + ("\n\n" + context if context else ""),
            tools=[types.Tool(function_declarations=decls)] if decls else None,
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True))

    async def stream(self) -> AsyncIterator[Event]:
        parts, calls, usage, started = [], [], Usage(), False
        async for chunk in await self.client.aio.models.generate_content_stream(model=self.model, contents=self.contents,
                                                                                 config=self.config):
            if not started:
                started = True
                yield Started(model=self.model)
            if chunk.usage_metadata:
                um = chunk.usage_metadata
                usage = Usage(um.prompt_token_count or 0, um.candidates_token_count or 0, um.cached_content_token_count or 0)
            for cand in chunk.candidates or []:
                for p in (cand.content.parts if cand.content and cand.content.parts else []):
                    parts.append(p)
                    if p.text and not getattr(p, "thought", False):
                        yield TextDelta(p.text)
                    if p.function_call:
                        calls.append(p.function_call)
        self.contents.append(self.t.Content(role="model", parts=parts))
        self._names = {}
        for fc in calls:
            cid = fc.id or f"g_{uuid.uuid4().hex[:8]}"
            self._names[cid] = fc.name
            yield ToolCall(cid, fc.name, dict(fc.args or {}))
        yield Finished("tool_use" if calls else "end_turn", usage, self.model)

    def add_tool_results(self, results: list[ToolResultIn]) -> None:
        self.contents.append(self.t.Content(role="user", parts=[
            self.t.Part.from_function_response(name=r.name, response={"error" if r.is_error else "result": json.loads(r.content)})
            for r in results]))


class GeminiProvider(LLMProvider):
    name, label = "gemini", "Google Gemini"

    def __init__(self, settings: Settings):
        self.settings, self._client = settings, None

    def available(self) -> bool:
        return bool(self.settings.gemini_api_key)

    def models(self) -> list[str]:
        return [m.strip() for m in self.settings.gemini_models.split(",") if m.strip()]

    @property
    def client(self):
        if self._client is None:
            from google import genai
            self._client = genai.Client(api_key=self.settings.gemini_api_key)
        return self._client

    def start(self, *, model, system, context, history, tools, effort) -> ProviderTurn:
        return GeminiTurn(self.client, model=model, system=system, context=context, history=history, tools=tools)

    async def complete_json(self, *, model, system, prompt, schema) -> dict:
        from google.genai import types
        r = await self.client.aio.models.generate_content(model=model, contents=prompt, config=types.GenerateContentConfig(
            system_instruction=system, response_mime_type="application/json", response_json_schema=schema))
        return json.loads(r.text)
