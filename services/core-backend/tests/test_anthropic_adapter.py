"""The Anthropic adapter against the real SDK, offline: a mock transport returns a recorded-format SSE stream,
so we check the request the SDK sends (fallbacks, effort, caching, eager input streaming) and our parsing."""

import json

import httpx2
from anthropic import AsyncAnthropic

from core_backend.integrations.llm.anthropic import AnthropicTurn
from core_backend.integrations.llm.base import ChatMessage, Finished, Started, TextDelta, ToolCall, ToolResultIn, ToolSpec


def sse(events):
    return "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events).encode()


STREAM = [
    {"type": "message_start", "message": {"id": "msg_1", "type": "message", "role": "assistant", "model": "claude-opus-5-5",
                                          "content": [], "stop_reason": None, "stop_sequence": None,
                                          "usage": {"input_tokens": 900, "output_tokens": 1, "cache_read_input_tokens": 800}}},
    {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
    {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "Let me check that. "}},
    {"type": "content_block_stop", "index": 0},
    {"type": "content_block_start", "index": 1, "content_block": {"type": "tool_use", "id": "toolu_1", "name": "get_loan_summary", "input": {}}},
    {"type": "content_block_delta", "index": 1, "delta": {"type": "input_json_delta", "partial_json": "{\"loan_id\": \"HL-0042"}},
    {"type": "content_block_delta", "index": 1, "delta": {"type": "input_json_delta", "partial_json": "-7781\"}"}},
    {"type": "content_block_stop", "index": 1},
    {"type": "message_delta", "delta": {"stop_reason": "tool_use", "stop_sequence": None}, "usage": {"output_tokens": 40}},
    {"type": "message_stop"},
]


async def test_request_shape_and_event_parsing():
    seen = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append((request, json.loads(request.content)))
        return httpx2.Response(200, headers={"content-type": "text/event-stream"}, content=sse(STREAM))

    client = AsyncAnthropic(api_key="test", http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(handler)))
    turn = AnthropicTurn(client, model="claude-opus-5-5", system="You are helpful.", context="Today is 27 Nov 2026.",
                         history=[ChatMessage("assistant", "Hi"), ChatMessage("user", "next emi?")],
                         tools=[ToolSpec("get_loan_summary", "Loan figures", {"type": "object", "properties": {"loan_id": {"type": "string"}},
                                                                            "required": ["loan_id"], "additionalProperties": False})],
                         effort="low", fallbacks=True)
    events = [e async for e in turn.stream()]
    req, body = seen[0]
    assert "server-side-fallback-2026-07-01" in req.headers["anthropic-beta"]
    assert body["fallbacks"] == "default" and body["output_config"] == {"effort": "low"}
    assert body["system"][0]["cache_control"] == {"type": "ephemeral"} and body["system"][1]["text"].startswith("Today")
    assert body["tools"][0]["eager_input_streaming"] is True and body["tools"][-1]["cache_control"] == {"type": "ephemeral"}
    assert body["messages"] == [{"role": "user", "content": "next emi?"}]      # leading assistant greeting dropped
    assert "thinking" not in body
    assert isinstance(events[0], Started) and events[0].model == "claude-opus-5-5"
    assert [e.text for e in events if isinstance(e, TextDelta)] == ["Let me check that. "]
    call = [e for e in events if isinstance(e, ToolCall)][0]
    assert call.name == "get_loan_summary" and call.args == {"loan_id": "HL-0042-7781"}
    fin = events[-1]
    assert isinstance(fin, Finished) and fin.stop_reason == "tool_use" and fin.usage.cache_read_tokens == 800

    turn.add_tool_results([ToolResultIn("toolu_1", "get_loan_summary", '{"emi": "₹22,093"}')])
    await anext(aiter(turn.stream()))
    body2 = seen[1][1]
    assert body2["messages"][1]["role"] == "assistant" and body2["messages"][1]["content"][1]["type"] == "tool_use"
    assert body2["messages"][2]["content"][0] == {"type": "tool_result", "tool_use_id": "toolu_1", "content": '{"emi": "₹22,093"}',
                                                  "is_error": False}
