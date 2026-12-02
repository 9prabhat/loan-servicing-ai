"""Timestamps follow the pinned business date (APP_TODAY) when set, so a request raised in the demo is
dated "today" like everything else, and "last month" means what the customer means."""

from __future__ import annotations

from datetime import UTC, date, datetime

_today: date | None = None


def configure(app_today: date | None) -> None:
    global _today
    _today = app_today


def now() -> datetime:
    t = datetime.now(UTC)
    return t.replace(year=_today.year, month=_today.month, day=_today.day) if _today else t
