"""Which providers and models are offered (only those whose credentials are present), and which one each
channel uses. The admin's choice is stored in `settings` and read on every turn."""

from __future__ import annotations

import time
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ...config import Settings
from ...models import Setting
from .anthropic import AnthropicProvider, BedrockProvider
from .base import LLMProvider
from .deepseek import DeepSeekProvider
from .gemini import GeminiProvider
from .openai import OpenAIProvider
from .stub import StubProvider

EFFORTS = ["low", "medium", "high"]


@dataclass
class Selection:
    provider: str
    model: str
    effort: str | None

    def label(self) -> str:
        return f"{self.provider}/{self.model}"

    def as_dict(self) -> dict:
        return {"provider": self.provider, "model": self.model, "effort": self.effort}


class Catalog:
    def __init__(self, settings: Settings, extra: dict[str, LLMProvider] | None = None):
        self.settings = settings
        self.providers: dict[str, LLMProvider] = {p.name: p for p in (
            AnthropicProvider(settings), BedrockProvider(settings), OpenAIProvider(settings), GeminiProvider(settings),
            DeepSeekProvider(settings), StubProvider())}
        self.providers.update(extra or {})
        self._cache: dict[str, tuple[float, Selection]] = {}

    def offered(self) -> list[dict]:
        """Providers for conversation turns (chat and voice). Reasoning-only providers are not offered here."""
        return [{"provider": p.name, "label": p.label, "models": p.models(), "efforts": EFFORTS if p.name in ("anthropic", "bedrock") else []}
                for p in self.providers.values() if p.available() and getattr(p, "turns", True)]

    def reasoning(self) -> Selection | None:
        """The model for reasoning tasks (insights): DeepSeek when its key is set, else None (insights by rule)."""
        s = self.settings
        p = self.providers.get(s.reasoning_provider)
        if p and p.available() and s.reasoning_model in p.models():
            return Selection(p.name, s.reasoning_model, s.reasoning_effort)
        return None

    def get(self, name: str) -> LLMProvider:
        p = self.providers.get(name)
        if not p or not p.available():
            raise KeyError(name)
        return p

    def default(self, channel: str) -> Selection:
        s = self.settings
        if s.llm_provider and s.llm_provider in self.providers and self.providers[s.llm_provider].available():
            p = self.providers[s.llm_provider]
            model = s.llm_model if s.llm_model in p.models() else p.models()[0]
            return Selection(p.name, model, None)
        if self.providers["openai"].available():          # OpenAI gpt-4o-mini for turns
            return Selection("openai", self.providers["openai"].models()[0], None)
        return Selection("stub", "stub-1", None)

    def valid(self, sel: Selection) -> bool:
        p = self.providers.get(sel.provider)
        return bool(p and p.available() and getattr(p, "turns", True) and sel.model in p.models())

    async def selection(self, session: AsyncSession, channel: str) -> Selection:
        hit = self._cache.get(channel)
        if hit and hit[0] > time.monotonic():
            return hit[1]
        row = (await session.execute(select(Setting).where(Setting.key == f"llm.{channel}"))).scalar_one_or_none()
        sel = Selection(row.value.get("provider"), row.value.get("model"), row.value.get("effort")) if row else None
        if sel is None or not self.valid(sel):
            sel = self.default(channel)
        self._cache[channel] = (time.monotonic() + 5, sel)     # other instances pick up a change within 5 s
        return sel

    def invalidate(self) -> None:
        self._cache.clear()
