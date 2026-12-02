"""DeepSeek through its OpenAI-compatible API:
base_url https://api.deepseek.com, `deepseek-flash`, `reasoning_effort`, streaming with usage. Used for
reasoning tasks only (insights over a finished conversation); conversation turns run on gpt-4o-mini."""

from __future__ import annotations

import json

from ...config import Settings
from .base import LLMProvider, ProviderTurn
from .openai import OpenAITurn

BASE_URL = "https://api.deepseek.com"
# From a requested effort to what DeepSeek accepts.
EFFORT = {"none": "none", "minimal": "none", "low": "low", "medium": "high", "high": "high", "xhigh": "max"}


class DeepSeekProvider(LLMProvider):
    name, label = "deepseek", "DeepSeek (reasoning tasks)"
    turns = False                      # not offered for chat or voice turns

    def __init__(self, settings: Settings):
        self.settings, self._client = settings, None

    def available(self) -> bool:
        return bool(self.settings.deepseek_api_key)

    def models(self) -> list[str]:
        return [m.strip() for m in self.settings.deepseek_models.split(",") if m.strip()]

    @property
    def client(self):
        if self._client is None:
            from openai import AsyncOpenAI
            self._client = AsyncOpenAI(api_key=self.settings.deepseek_api_key, base_url=BASE_URL, max_retries=1, timeout=120)
        return self._client

    def start(self, *, model, system, context, history, tools, effort) -> ProviderTurn:
        return OpenAITurn(self.client, model=model, system=system, context=context, history=history, tools=tools, effort=None)

    async def complete_json(self, *, model, system, prompt, schema) -> dict:
        """JSON mode with the schema in the instructions; the caller validates and falls back by rule."""
        effort = EFFORT.get(self.settings.reasoning_effort, "high")
        r = await self.client.chat.completions.create(
            model=model, response_format={"type": "json_object"}, reasoning_effort=effort,
            max_tokens=4096 if effort == "none" else 16384,
            messages=[{"role": "system", "content": f"{system}\nReply with one JSON object only, matching this JSON schema:\n"
                                                    f"{json.dumps(schema)}"},
                      {"role": "user", "content": prompt}])
        return json.loads(r.choices[0].message.content)
