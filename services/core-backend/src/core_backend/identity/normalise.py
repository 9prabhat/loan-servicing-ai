"""Identifier classification, date-of-birth parsing and father's-name matching. Pure functions."""

from __future__ import annotations

import re
from datetime import date

LOAN_RE = re.compile(r"^([A-Za-z]{2})[\s-]*(\d{4})[\s-]*(\d{4})$")
HONORIFICS = {"shri", "sri", "shree", "mr", "late"}
MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


def classify(identifier: str) -> tuple[str, str] | None:
    """('loan_number', 'HL-0042-7781') | ('email', 'a@b.c') | ('mobile', '9820041210') | None.
    Tolerates speech-to-text spacing and punctuation: "H L 0 0 4 2, 7 7 8 1", "(982) 004-1210", "9 8 2 0 ..." """
    raw = (identifier or "").strip()
    if not raw:
        return None
    if "@" in raw:
        email = re.sub(r"\s+", "", raw).strip(".,;").lower()
        return ("email", email) if re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email) else None
    compact = re.sub(r"[^A-Za-z0-9]", "", raw)
    m = re.fullmatch(r"([A-Za-z]{2})(\d{8})", compact)
    if m:
        return "loan_number", f"{m.group(1).upper()}-{m.group(2)[:4]}-{m.group(2)[4:]}"
    digits = re.sub(r"\D", "", raw)
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    elif len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    if len(digits) == 10 and digits[0] in "6789":
        return "mobile", digits
    return None


_MONTH = r"(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"


def _valid(y: int, m: int, d: int) -> date | None:
    try:
        return date(y, m, d)
    except ValueError:
        return None


def parse_dob(text: str) -> date | None:
    """Find a date in what the customer said or typed and read it day-first, as in India.

    Accepts 1989-08-14, 14/08/1989, 14-08-1989, 14.08.1989, 14 Aug 1989, 14th of August 1989, August 14, 1989,
    with surrounding words and punctuation ("the 14th of August 19 89."). A numeric date is read month-first
    only when day-first is impossible (08/14/1989).
    """
    s = " ".join((text or "").lower().replace(",", " ").split())
    s = re.sub(r"\b(1[89]|20)\s+(\d{2})\b", r"\1\2", s)          # "19 89", as numerals mode writes a spoken year
    s = re.sub(r"(\d+)(st|nd|rd|th)\b", r"\1", s)
    m = re.search(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b", s)
    if m:
        return _valid(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    m = re.search(r"\b(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})\b", s)
    if m:
        a, b, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        return _valid(y, b, a) or _valid(y, a, b)
    m = re.search(rf"\b(\d{{1,2}})\s+(?:of\s+)?{_MONTH}\.?\s+(\d{{4}})\b", s)
    if m:
        return _valid(int(m.group(3)), MONTHS[m.group(2)[:3]], int(m.group(1)))
    m = re.search(rf"\b{_MONTH}\.?\s+(\d{{1,2}})\s+(\d{{4}})\b", s)
    if m:
        return _valid(int(m.group(3)), MONTHS[m.group(1)[:3]], int(m.group(2)))
    return None


def normalise_name(name: str) -> str:
    s = (name or "").lower().replace(".", " ")
    s = re.sub(r"[^a-z\s]", " ", s)
    tokens = [t for t in s.split() if t not in HONORIFICS]
    return " ".join(tokens)


def names_match(given: str, stored: str) -> bool:
    a, b = normalise_name(given).split(), normalise_name(stored).split()
    if not a or not b:
        return False
    if a == b:
        return True
    return len(a) >= 2 and len(b) >= 2 and a[0] == b[0] and a[-1] == b[-1]


def mentions_dob_or_name(text: str, dob: date | None, father_name: str | None) -> bool:
    """Used to redact transcript messages that carried the verification details."""
    if dob and parse_dob(text) == dob:
        return True
    if father_name:
        tokens = normalise_name(father_name).split()
        norm = f" {normalise_name(text)} "
        if tokens and f" {' '.join(tokens)} " in norm:
            return True
        if len(tokens) >= 2 and f" {tokens[0]} " in norm and f" {tokens[-1]} " in norm:
            return True
    return False
