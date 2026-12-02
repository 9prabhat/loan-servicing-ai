"""One place for time. APP_TODAY pins the business date so demo figures are reproducible;
timestamps stay real so latency and locks are measured in real time."""

from __future__ import annotations

from datetime import UTC, date, datetime

_today: date | None = None


def configure(app_today: date | None) -> None:
    global _today
    _today = app_today


def today() -> date:
    return _today or date.today()


def now() -> datetime:
    return datetime.now(UTC)


def aware(d: datetime | None) -> datetime | None:
    """SQLite returns naive datetimes; treat them as UTC."""
    return d.replace(tzinfo=UTC) if d is not None and d.tzinfo is None else d
