"""Sentence-level grounding gate (ADR 0003).

Every amount, percentage and date in a reply sentence must be found among the facts: this conversation's
tool outputs, figures the customer stated, and today's date. An amount also matches a fact rounded to
the rupee. The first failing sentence and everything after it in the reply are dropped and replaced
with one safe line; the refusal is counted.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

SAFE_LINE = "I couldn't confirm that figure, so I won't guess. I can raise a request for the team to check."

_NUM = r"\d[\d,]*(?:\.\d{1,2})?"
AMOUNT = re.compile(rf"(?:₹|\bRs\.?|\bINR)\s?({_NUM})|\b({_NUM})\s?(?:rupees\b|/-)", re.I)
PERCENT = re.compile(r"(\d+(?:\.\d+)?)\s?(?:%|per\s?cent\b)", re.I)
_MON = r"jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?"
DATE_DMY = re.compile(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?({_MON})\b\.?(?:,?\s+(\d{{4}}))?", re.I)
DATE_MDY = re.compile(rf"\b({_MON})\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?\b(?:,?\s+(\d{{4}}))?", re.I)
DATE_ISO = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
DATE_NUM = re.compile(r"\b(\d{1,2})/(\d{1,2})/(\d{4})\b")
MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}
PLAIN_NUMBER = re.compile(r"^-?\d+(?:\.\d+)?$")
EMAIL = re.compile(r"([\w.+\-•*]+)@([\w\-]+(?:\.[\w\-]+)+)")


def find_emails(text: str) -> list[tuple[str, str]]:
    """(first visible character of the local part, domain), so a masked read-back still matches."""
    out = []
    for m in EMAIL.finditer(text):
        local = re.sub(r"[^\w]", "", m.group(1))
        out.append(((local[:1] or "").lower(), m.group(2).lower().rstrip(".")))
    return out


def _dec(s: str) -> Decimal | None:
    try:
        return Decimal(s.replace(",", ""))
    except (InvalidOperation, ValueError):
        return None


def find_amounts(text: str) -> list[Decimal]:
    out = []
    for m in AMOUNT.finditer(text):
        d = _dec(m.group(1) or m.group(2))
        if d is not None:
            out.append(d)
    return out


def find_percents(text: str) -> list[Decimal]:
    return [d for d in (_dec(m.group(1)) for m in PERCENT.finditer(text)) if d is not None]


def find_dates(text: str) -> list[tuple[int, int, int | None]]:
    """(day, month, year or None)."""
    out: list[tuple[int, int, int | None]] = []
    spans: list[tuple[int, int]] = []
    for m in DATE_ISO.finditer(text):
        out.append((int(m.group(3)), int(m.group(2)), int(m.group(1))))
        spans.append(m.span())
    for m in DATE_NUM.finditer(text):
        out.append((int(m.group(1)), int(m.group(2)), int(m.group(3))))
        spans.append(m.span())
    for m in DATE_DMY.finditer(text):
        out.append((int(m.group(1)), MONTHS[m.group(2)[:3].lower()], int(m.group(3)) if m.group(3) else None))
        spans.append(m.span())
    for m in DATE_MDY.finditer(text):
        if any(a <= m.start() < b for a, b in spans):
            continue
        out.append((int(m.group(2)), MONTHS[m.group(1)[:3].lower()], int(m.group(3)) if m.group(3) else None))
    return [d for d in out if 1 <= d[0] <= 31 and 1 <= d[1] <= 12]


@dataclass
class Facts:
    numbers: set[Decimal] = field(default_factory=set)
    dates: set[tuple[int, int, int]] = field(default_factory=set)
    emails: set[tuple[str, str]] = field(default_factory=set)

    def add_date(self, d: date) -> None:
        self.dates.add((d.day, d.month, d.year))

    def add_text(self, text: str) -> None:
        self.emails.update(find_emails(text))
        self.numbers.update(find_amounts(text))
        self.numbers.update(find_percents(text))
        for d, m, y in find_dates(text):
            if y:
                self.dates.add((d, m, y))
            else:
                self.dates.add((d, m, 0))     # a stated day and month with no year

    def add_json(self, value) -> None:
        if isinstance(value, dict):
            for v in value.values():
                self.add_json(v)
        elif isinstance(value, list):
            for v in value:
                self.add_json(v)
        elif isinstance(value, bool) or value is None:
            return
        elif isinstance(value, (int, float, Decimal)):
            self.numbers.add(Decimal(str(value)))
        elif isinstance(value, str):
            s = value.strip()
            if PLAIN_NUMBER.match(s.replace(",", "")):
                d = _dec(s)
                if d is not None:
                    self.numbers.add(d)
            self.add_text(s)

    def amount_ok(self, v: Decimal) -> bool:
        if v in self.numbers:
            return True
        return any(f.quantize(Decimal("1"), rounding=ROUND_HALF_UP) == v for f in self.numbers)

    def percent_ok(self, v: Decimal) -> bool:
        return v in self.numbers

    def date_ok(self, d: int, m: int, y: int | None) -> bool:
        if y is None:
            return any(fd == d and fm == m for fd, fm, _ in self.dates)
        return (d, m, y) in self.dates or (d, m, 0) in self.dates


def unsupported(sentence: str, facts: Facts) -> list[str]:
    bad = [f"amount {v}" for v in find_amounts(sentence) if not facts.amount_ok(v)]
    bad += [f"percent {v}" for v in find_percents(sentence) if not facts.percent_ok(v)]
    bad += [f"date {d}/{m}/{y or ''}" for d, m, y in find_dates(sentence) if not facts.date_ok(d, m, y)]
    bad += [f"email {e[0]}…@{e[1]}" for e in find_emails(sentence) if e not in facts.emails]
    return bad


ABBREVIATIONS = ("rs", "e.g", "i.e", "no", "mr", "mrs", "ms", "dr", "approx", "vs", "st", "etc", "jan", "feb", "mar", "apr",
                 "jun", "jul", "aug", "sep", "sept", "oct", "nov", "dec")
BOUNDARY = re.compile(r"(?<=[.!?])[\"')\]]*\s+(?=[A-Z0-9₹\"'(\[*•-])|\n+")


class SentenceBuffer:
    """Turns a token stream into sentences. Decimal points and common abbreviations do not end a sentence."""

    def __init__(self) -> None:
        self.buf = ""

    def feed(self, text: str) -> list[str]:
        self.buf += text
        out, start = [], 0
        for m in BOUNDARY.finditer(self.buf):
            candidate = self.buf[start:m.start()]
            if not m.group(0).startswith("\n"):
                last = re.search(r"([A-Za-z.]+)\.$", candidate.rstrip("\"')]"))
                if last and last.group(1).lower().rstrip(".") in ABBREVIATIONS:
                    continue
            if candidate.strip():
                out.append(candidate.strip())
            start = m.end()
        self.buf = self.buf[start:]
        return out

    def flush(self) -> list[str]:
        rest, self.buf = self.buf.strip(), ""
        return [rest] if rest else []


@dataclass
class Gate:
    facts: Facts
    refused: bool = False
    refusals: int = 0
    passed: list[str] = field(default_factory=list)
    failures: list[tuple[str, list[str]]] = field(default_factory=list)

    def process(self, sentences: list[str]) -> list[str]:
        out = []
        for s in sentences:
            if self.refused:
                continue
            bad = unsupported(s, self.facts)
            if bad:
                self.refused = True
                self.refusals += 1
                self.failures.append((s, bad))
                out.append(SAFE_LINE)
            else:
                out.append(s)
        self.passed.extend(out)
        return out
