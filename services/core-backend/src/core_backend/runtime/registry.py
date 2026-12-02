"""Tool registry. A tool is an async function with a Pydantic argument model; its JSON schema is
generated with additionalProperties: false, and the registry records kind, scope and timeout."""

from __future__ import annotations

import inspect
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

from pydantic import BaseModel, ConfigDict

from ..integrations.llm.base import ToolSpec


class Args(BaseModel):
    model_config = ConfigDict(extra="forbid")


class NoArgs(Args):
    pass


class ToolError(Exception):
    """A business-rule refusal the model should see and explain (bad date range, unknown category...)."""


@dataclass
class ToolResult:
    data: dict
    card: dict | None = None
    is_error: bool = False
    audit_target: str | None = None


@dataclass
class ToolDef:
    name: str
    kind: str                 # read | action | check
    scope: str                # customer | public
    timeout_ms: int
    description: str
    args_model: type[Args]
    fn: Callable[..., Awaitable[ToolResult]]
    idempotent_by: list[str] | None = None   # action args that make up the idempotency key (default: all)
    extra: dict[str, Any] = field(default_factory=dict)

    def spec(self) -> ToolSpec:
        schema = self.args_model.model_json_schema()
        schema.pop("title", None)
        for prop in schema.get("properties", {}).values():
            prop.pop("title", None)
        schema["additionalProperties"] = False
        schema.setdefault("properties", {})
        return ToolSpec(self.name, self.description, schema)


REGISTRY: dict[str, ToolDef] = {}


def tool(*, name: str, kind: str, description: str, scope: str = "customer", timeout_ms: int = 2000,
         idempotent_by: list[str] | None = None):
    def wrap(fn):
        params = list(inspect.signature(fn).parameters.values())
        args_model = params[1].annotation if len(params) > 1 else NoArgs
        if isinstance(args_model, str):
            args_model = fn.__globals__[args_model]
        REGISTRY[name] = ToolDef(name, kind, scope, timeout_ms, description, args_model, fn, idempotent_by)
        return fn
    return wrap


def get(name: str) -> ToolDef | None:
    from .. import tools  # noqa: F401  (registers every tool on first use)
    return REGISTRY.get(name)


def specs(names: list[str]) -> list[ToolSpec]:
    return [get(n).spec() for n in names if get(n)]
