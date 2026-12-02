"""The identity check: no login. One code path serves the in-chat form and the verify_identity tool.

1. Classify the identifier; hash it. 2. Refuse if that hash has 3 mismatches in 30 minutes.
3. Look it up in the LMS (not found counts as a mismatch). 4. Date of birth must match exactly;
5. Record the outcome only. 6. Reply generically. (Identifier + date of birth: the user's call, 2 Dec 2026.)
"""

from __future__ import annotations

import hashlib
import math
from datetime import timedelta

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import async_sessionmaker

from ..clock import aware, now
from ..ids import new_id
from ..integrations.lms import LMSClient
from ..models import Conversation, IdentityCheck, Message
from .normalise import classify, mentions_dob_or_name, parse_dob

REDACTED = "[identity details shared]"


def identifier_hash(kind: str, value: str) -> str:
    return hashlib.sha256(f"{kind}:{value}".encode()).hexdigest()


class IdentityService:
    def __init__(self, lms: LMSClient, sessionmaker: async_sessionmaker):
        self.lms, self.sessionmaker = lms, sessionmaker

    async def verify(self, *, conversation_id: str, identifier: str, date_of_birth: str,
                     channel: str, max_tries: int = 3, lock_minutes: int = 30) -> dict:
        parsed = classify(identifier)
        kind, value = parsed or ("unknown", (identifier or "").strip().lower())
        h = identifier_hash(kind, value)
        window_start = now() - timedelta(minutes=lock_minutes)
        async with self.sessionmaker() as s:
            fails = (await s.execute(select(IdentityCheck.at).where(
                IdentityCheck.identifier_hash == h, IdentityCheck.outcome == "mismatch",
                IdentityCheck.at >= window_start).order_by(IdentityCheck.at))).scalars().all()
            if len(fails) >= max_tries:
                s.add(IdentityCheck(id=new_id("idc"), conversation_id=conversation_id, identifier_type=kind,
                                    identifier_hash=h, outcome="locked", try_no=len(fails) + 1, channel=channel))
                await s.commit()
                unlock = aware(fails[-max_tries]) + timedelta(minutes=lock_minutes)
                return {"status": "locked", "retry_after_minutes": max(1, math.ceil((unlock - now()).total_seconds() / 60))}

            customer = await self.lms.lookup_customer(kind, value) if parsed else None
            dob = parse_dob(date_of_birth)
            ok = bool(customer and dob and dob.isoformat() == customer["dob"])
            if ok:
                s.add(IdentityCheck(id=new_id("idc"), conversation_id=conversation_id, identifier_type=kind,
                                    identifier_hash=h, outcome="matched", try_no=len(fails) + 1, channel=channel))
                first = customer["name"].split()[0]
                await s.execute(update(Conversation).where(Conversation.id == conversation_id).values(
                    customer_ref=customer["customer_id"], customer_first_name=first, verified_at=now(),
                    identifier_type=kind, last_activity_at=now()))
                await s.commit()
                return {"status": "matched", "first_name": first, "customer_id": customer["customer_id"]}
            s.add(IdentityCheck(id=new_id("idc"), conversation_id=conversation_id, identifier_type=kind,
                                identifier_hash=h, outcome="mismatch", try_no=len(fails) + 1, channel=channel))
            await s.commit()
            tries_left = max_tries - (len(fails) + 1)
            if tries_left <= 0:
                return {"status": "locked", "retry_after_minutes": lock_minutes}
            return {"status": "not_matched", "tries_left": tries_left}

    async def redact_messages(self, conversation_id: str, date_of_birth: str) -> int:
        """Replace any stored customer message that carried the date of birth."""
        dob = parse_dob(date_of_birth)
        async with self.sessionmaker() as s:
            msgs = (await s.execute(select(Message).where(Message.conversation_id == conversation_id, Message.role == "user",
                                                          Message.redacted.is_(False)))).scalars().all()
            n = 0
            for m in msgs:
                if mentions_dob_or_name(m.text, dob, None):
                    m.text, m.redacted = REDACTED, True
                    n += 1
            await s.commit()
            return n

    async def recent_failures(self, conversation_id: str) -> int:
        async with self.sessionmaker() as s:
            return (await s.execute(select(func.count()).select_from(IdentityCheck).where(
                IdentityCheck.conversation_id == conversation_id, IdentityCheck.outcome != "matched"))).scalar_one()
