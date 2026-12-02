"""A voice turn cut off mid-reply (barge-in, supersede, hang-up) keeps a record of what was said, and the
voice service's `interrupted` event sets what the caller actually heard, whichever arrives first."""

from sqlalchemy import select

from core_backend.models import Message, Turn

from .conftest import PRIYA, Convo


async def _cut_after_first_sentence(rt, cid: str) -> str:
    agen = rt.run_turn(cid, "How much do I need to close my home loan today?", "voice")
    turn_id = None
    async for ev, data in agen:
        if ev == "turn":
            turn_id = data["turn_id"]
        if ev == "text":
            break
    await agen.aclose()          # what a closed SSE connection does to the generator
    return turn_id


async def _verified_voice(client):
    c = await Convo(client, channel="voice").start()
    await c.say("hi")
    assert (await c.verify(PRIYA))["status"] == "matched"
    return c


async def test_cancelled_turn_is_stored_then_spoken_text_set(client, core):
    c = await _verified_voice(client)
    rt = core.state.runtime
    turn_id = await _cut_after_first_sentence(rt, c.id)
    async with rt.sessionmaker() as s:
        msg = (await s.execute(select(Message).where(Message.turn_id == turn_id, Message.role == "assistant"))).scalar_one()
        assert msg.text and msg.spoken_text is None
        assert (await s.get(Turn, turn_id)).status == "cancelled"
    r = await client.post(f"/v1/conversations/{c.id}/events", headers=c.h,
                          json={"type": "interrupted", "turn_id": turn_id, "spoken_text": "To close your home loan"})
    assert r.status_code == 200
    convo = (await client.get(f"/v1/conversations/{c.id}", headers=c.h)).json()
    assert any(m["text"] == "To close your home loan" for m in convo["messages"])   # history shows what was heard


async def test_interrupted_event_before_the_turn_is_stored(client, core):
    c = await _verified_voice(client)
    r = await client.post(f"/v1/conversations/{c.id}/events", headers=c.h,
                          json={"type": "interrupted", "turn_id": "t_early", "spoken_text": "Your next"})
    assert r.status_code == 200
    async with core.state.runtime.sessionmaker() as s:
        msg = (await s.execute(select(Message).where(Message.turn_id == "t_early"))).scalar_one()
        assert msg.text == "Your next" and msg.spoken_text == "Your next"
