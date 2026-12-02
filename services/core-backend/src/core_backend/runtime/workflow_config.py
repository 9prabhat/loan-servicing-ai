"""Workflow YAML: the reusable part. A new workflow is a file, not new runtime code."""

from __future__ import annotations

from pathlib import Path

import yaml
from pydantic import BaseModel, Field

WORKFLOW_DIR = Path(__file__).resolve().parent.parent / "workflows"


class ChannelStyle(BaseModel):
    style: str
    effort: str | None = None
    filler_after_ms: int | None = None


class Verification(BaseModel):
    identify_by: list[str]
    confirm: list[str]
    max_tries: int = 3
    lock_minutes: int = 30
    idle_minutes: int = 15


class Insights(BaseModel):
    fields: dict[str, str] = Field(default_factory=dict)


class Workflow(BaseModel):
    id: str
    version: int
    name: str
    persona: str
    greeting: str
    channels: dict[str, ChannelStyle]
    verification: Verification | None = None
    tools: list[str]
    channel_tools: dict[str, list[str]] = Field(default_factory=dict)
    sr_categories: list[str] = Field(default_factory=list)
    rules: list[str] = Field(default_factory=list)
    insights: Insights = Field(default_factory=Insights)

    def tools_for(self, channel: str, verified: bool) -> list[str]:
        if self.verification and not verified:
            return ["verify_identity"]
        base = (["verify_identity"] if self.verification else []) + self.tools + self.channel_tools.get(channel, [])
        return [t for t in base if t != "verify_identity" or not verified]


def load_workflows(directory: Path = WORKFLOW_DIR) -> dict[str, Workflow]:
    out = {}
    for p in sorted(directory.glob("*.yaml")):
        wf = Workflow.model_validate(yaml.safe_load(p.read_text()))
        out[wf.id] = wf
    return out
