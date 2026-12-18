"""llm/chatgpt.py 단위 테스트 (인프라 레이어).

httpx.MockTransport 로 Responses API 의 SSE 스트림을 흉내 낸다. 실제 계정·네트워크는 필요 없다.
검증 대상: 요청 변환(내부 형식 → Responses input·tools, 플랜 경로 규칙), 스트림을 답 하나로 모으기, 실패 경로의 내부 예외 변환.
"""
import json

import httpx
import pytest

from src.llm.chatgpt import ChatGPTClient, message_to_items, tools_to_json
from src.llm.config import ChatGPTSettings
from src.llm.exceptions import LLMAuthError, LLMConnectionError, LLMResponseError
from src.message import Message, ToolCall, ToolSpec

TOOLS = [ToolSpec("web_search", "웹 검색", {"type": "object"})]


class FakeAuth:
    def __init__(self, error: Exception | None = None):
        self.error = error

    async def access_token(self) -> str:
        if self.error:
            raise self.error
        return "tok-123"


def sse(*events: dict) -> bytes:
    """Responses API 스트림 모양: 'event: <type>' + 'data: <json>' + 빈 줄."""
    return "".join(f"event: {e['type']}\ndata: {json.dumps(e, ensure_ascii=False)}\n\n" for e in events).encode()


def completed(*output: dict) -> dict:
    return {"type": "response.completed", "response": {"status": "completed", "output": list(output), "usage": {"total_tokens": 3}}}


def text_item(text: str) -> dict:
    return {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": text, "annotations": []}]}


def call_item(call_id: str, name: str, arguments) -> dict:
    return {"type": "function_call", "call_id": call_id, "namespace": "tinker", "name": name, "arguments": arguments}


def make_client(handler, auth=None, **settings) -> ChatGPTClient:
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return ChatGPTClient(http, ChatGPTSettings(_env_file=None, **settings), auth or FakeAuth())


def ok(*output: dict) -> httpx.Response:
    # 실제 스트림처럼 앞에 진행 이벤트가 온다. 답은 response.completed 의 output 만 본다.
    return httpx.Response(200, content=sse({"type": "response.created"}, {"type": "response.output_text.delta", "delta": "x"}, completed(*output)))


# ---------- 요청 ----------

async def test_request_follows_plan_rules():
    seen = {}

    def handler(req: httpx.Request) -> httpx.Response:
        seen["url"], seen["auth"], seen["body"] = str(req.url), req.headers["Authorization"], json.loads(req.content)
        return ok(text_item("안녕"))

    await make_client(handler, model="m-1").chat([Message("system", "너는 비서다."), Message("user", "안녕")])
    assert seen["url"] == "https://api.openai.com/v1/responses"
    assert seen["auth"] == "Bearer tok-123"
    body = seen["body"]
    assert (body["model"], body["store"], body["stream"]) == ("m-1", False, True)
    # 플랜 경로가 거절하는 필드는 보내지 않는다
    assert not {"temperature", "top_p", "max_output_tokens", "previous_response_id", "tools"} & set(body)


async def test_system_becomes_developer_message_in_place():
    """플랜 경로는 system 역할을 거절한다. 위치를 바꾸지 않고 developer 로 보낸다."""
    items = [i for m in [Message("system", "규칙"), Message("user", "질문")] for i in message_to_items(m)]
    assert items == [{"role": "developer", "content": "규칙"}, {"role": "user", "content": "질문"}]


def test_tool_turn_is_converted_to_function_call_items():
    msgs = [
        Message("user", "서울 날씨"),
        Message("assistant", "", (ToolCall("c1", "web_search", '{"query":"서울 날씨"}'), ToolCall("c2", "web_search", "{}"))),
        Message("tool", "맑음", tool_call_id="c1"),
        Message("tool", "흐림", tool_call_id="c2"),
        Message("assistant", "맑아요."),
    ]
    assert [i for m in msgs for i in message_to_items(m)] == [
        {"role": "user", "content": "서울 날씨"},
        {"type": "function_call", "call_id": "c1", "namespace": "tinker", "name": "web_search", "arguments": '{"query":"서울 날씨"}'},
        {"type": "function_call", "call_id": "c2", "namespace": "tinker", "name": "web_search", "arguments": "{}"},
        {"type": "function_call_output", "call_id": "c1", "output": "맑음"},
        {"type": "function_call_output", "call_id": "c2", "output": "흐림"},
        {"role": "assistant", "content": "맑아요."},
    ]


def test_assistant_text_with_tool_calls_keeps_both():
    items = message_to_items(Message("assistant", "찾아볼게", (ToolCall("c1", "web_search", "{}"),)))
    assert [i.get("role") or i["type"] for i in items] == ["assistant", "function_call"]


def test_tools_are_function_tools_in_one_namespace():
    """GPT 내장 툴(web_search 등)이 아니라 우리가 정의한 function tool 만 보낸다."""
    assert tools_to_json(TOOLS) == [{
        "type": "namespace",
        "name": "tinker",
        "description": "Tinker 가 제공하는 툴",
        "tools": [{"type": "function", "name": "web_search", "description": "웹 검색", "parameters": {"type": "object"}}],
    }]


async def test_tools_are_sent_when_given():
    seen = {}

    def handler(req):
        seen["body"] = json.loads(req.content)
        return ok(text_item("ok"))

    await make_client(handler).chat([Message("user", "q")], TOOLS)
    assert seen["body"]["tools"] == tools_to_json(TOOLS)


@pytest.mark.parametrize("tools", [None, []], ids=["none", "empty-list"])
async def test_tools_field_is_omitted_without_tools(tools):
    seen = {}

    def handler(req):
        seen["body"] = json.loads(req.content)
        return ok(text_item("ok"))

    await make_client(handler).chat([Message("user", "q")], tools)
    assert "tools" not in seen["body"]


# ---------- 응답 ----------

async def test_text_reply_is_returned_untouched():
    raw = "  <think>생각</think>\n답변  "
    reply = await make_client(lambda req: ok(text_item(raw))).chat([Message("user", "q")])
    assert reply == Message("assistant", raw)


async def test_multiple_text_parts_are_joined_and_reasoning_is_ignored():
    reasoning = {"type": "reasoning", "summary": []}
    reply = await make_client(lambda req: ok(reasoning, text_item("앞"), text_item("뒤"))).chat([Message("user", "q")])
    assert reply == Message("assistant", "앞뒤")


async def test_function_calls_are_parsed_in_order():
    resp = ok(call_item("c1", "web_search", '{"query":"a"}'), call_item("c2", "web_search", "{not json"))
    reply = await make_client(lambda req: resp).chat([Message("user", "q")], TOOLS)
    assert reply == Message("assistant", "", (ToolCall("c1", "web_search", '{"query":"a"}'), ToolCall("c2", "web_search", "{not json")))


async def test_sse_comments_and_done_marker_are_tolerated():
    body = b": keep-alive\n\n" + sse(completed(text_item("ok"))) + b"data: [DONE]\n\n"
    reply = await make_client(lambda req: httpx.Response(200, content=body)).chat([Message("user", "q")])
    assert reply.content == "ok"


# ---------- 실패 경로 ----------

async def test_auth_error_is_passed_through_before_request():
    called = []
    c = make_client(lambda req: called.append(req) or ok(), auth=FakeAuth(LLMAuthError("로그인 필요")))
    with pytest.raises(LLMAuthError):
        await c.chat([Message("user", "q")])
    assert called == []


@pytest.mark.parametrize("exc", [httpx.ConnectError("refused"), httpx.ReadTimeout("t"), httpx.RemoteProtocolError("cut")])
async def test_transport_errors_become_connection_error(exc):
    def handler(req):
        raise exc

    with pytest.raises(LLMConnectionError) as info:
        await make_client(handler).chat([Message("user", "q")])
    assert info.value.__cause__ is exc


@pytest.mark.parametrize(("status", "expected"), [(401, LLMAuthError), (403, LLMAuthError), (400, LLMResponseError), (429, LLMResponseError), (503, LLMResponseError)])
async def test_http_error_status_is_converted(status, expected):
    body = {"error": {"code": "subscription_sharing_x", "message": "m"}}
    with pytest.raises(expected) as info:
        await make_client(lambda req: httpx.Response(status, json=body)).chat([Message("user", "q")])
    assert str(status) in str(info.value) and "subscription_sharing_x" in str(info.value)


async def test_usage_limit_points_to_usage_page():
    body = {"error": {"code": "subscription_sharing_usage_limit_exceeded"}}
    with pytest.raises(LLMResponseError, match="chatgpt.com/settings/usage"):
        await make_client(lambda req: httpx.Response(429, json=body)).chat([Message("user", "q")])


@pytest.mark.parametrize(
    "events",
    [
        [{"type": "response.failed", "response": {"error": {"code": "subscription_sharing_usage_limit_exceeded"}}}],
        [{"type": "response.incomplete", "response": {"incomplete_details": {"reason": "max_output_tokens"}}}],
        [{"type": "error", "code": "server_error", "message": "boom"}],
        [{"type": "response.output_text.delta", "delta": "반쯤"}],  # completed 없이 끝남
        [{"type": "response.completed"}],  # response 없음
        [{"type": "response.completed", "response": {"output": [{"type": "function_call", "call_id": "c1", "name": "web_search", "arguments": {"q": 1}}]}}],
        [{"type": "response.completed", "response": {"output": [{"type": "message"}]}}],
    ],
    ids=["failed", "incomplete", "error-event", "no-completed", "completed-without-response", "arguments-not-string", "message-without-content"],
)
async def test_stream_failures_become_response_error(events):
    with pytest.raises(LLMResponseError):
        await make_client(lambda req: httpx.Response(200, content=sse(*events))).chat([Message("user", "q")])


async def test_non_json_event_becomes_response_error():
    with pytest.raises(LLMResponseError):
        await make_client(lambda req: httpx.Response(200, content=b"data: {oops\n\n")).chat([Message("user", "q")])
