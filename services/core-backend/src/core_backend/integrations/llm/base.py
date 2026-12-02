"""The thin provider interface (ADR 0005). The runtime needs exact streaming text and tool-call events,
so each provider is a small adapter over its own SDK."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Literal


@dataclass
class ChatMessage:
    role: Literal["user", "assistant"]
    text: str


@dataclass
class ToolSpec:
    name: str
    description: str
    input_schema: dict


@dataclass
class Started:
    model: str            # the model actually serving (differs after a server-side fallback)


@dataclass
class TextDelta:
    text: str


@dataclass
class ToolCall:
    id: str
    name: str
    args: dict
    parse_error: str | None = None


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0


@dataclass
class Finished:
    stop_reason: str      # end_turn | tool_use | max_tokens | refusal
    usage: Usage = field(default_factory=Usage)
    model: str = ""


Event = Started | TextDelta | ToolCall | Finished


@dataclass
class ToolResultIn:
    call_id: str
    name: str
    content: str          # JSON text
    is_error: bool = False


class ProviderTurn(ABC):
    """One customer turn. `stream()` is one model request; tool results are appended, never edited."""

    @abstractmethod
    def stream(self) -> AsyncIterator[Event]: ...

    @abstractmethod
    def add_tool_results(self, results: list[ToolResultIn]) -> None: ...


class LLMProvider(ABC):
    name: str
    label: str

    @abstractmethod
    def available(self) -> bool: ...

    @abstractmethod
    def models(self) -> list[str]: ...

    @abstractmethod
    def start(self, *, model: str, system: str, context: str, history: list[ChatMessage], tools: list[ToolSpec],
              effort: str | None) -> ProviderTurn:
        """`system` is stable (cacheable); `context` is per-conversation (today, the verified customer's loans)."""

    @abstractmethod
    async def complete_json(self, *, model: str, system: str, prompt: str, schema: dict) -> dict: ...


def merge_roles(history: list[ChatMessage]) -> list[ChatMessage]:
    """Providers want alternating roles starting with user: merge neighbours, drop empties."""
    out: list[ChatMessage] = []
    for m in history:
        if not m.text.strip():
            continue
        if out and out[-1].role == m.role:
            out[-1] = ChatMessage(m.role, out[-1].text + "\n" + m.text)
        else:
            out.append(ChatMessage(m.role, m.text))
    while out and out[0].role != "user":
        out.pop(0)
    return out
