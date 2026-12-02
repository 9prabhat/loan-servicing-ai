"""Cards: details shown in the chat window, built in code from tool rows (never by the model)."""

from __future__ import annotations

from ..ids import new_id


def card(kind: str, title: str, *, subtitle: str | None = None, rows: list[list[str]] | None = None,
         table: dict | None = None, actions: list[dict] | None = None, note: str | None = None, pdf: bool = False,
         loan_id: str | None = None, extra: dict | None = None) -> dict:
    c = {"card_id": new_id("cd", 5), "kind": kind, "title": title, "subtitle": subtitle, "rows": rows or [],
         "table": table, "actions": actions or [], "note": note, "pdf": pdf, "loan_id": loan_id}
    return c | (extra or {})


def identity_form(workflow_id: str, identify_by: list[str], tries_left: int | None = None) -> dict:
    return card("identity", "Confirm it's you", subtitle="No login needed. We'll match these with our records.",
                extra={"identify_by": identify_by, "confirm": ["date_of_birth", "father_name"], "tries_left": tries_left,
                       "workflow": workflow_id})
