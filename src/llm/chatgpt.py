"""ChatGPT 플랜 클라이언트 (인프라 레이어). LLMClient 계약(llm/client.py)의 클라우드 구현.

역할: 사용자의 ChatGPT 구독 플랜으로 공개 Responses API(POST /v1/responses)와 통신한다.
- 내부 형식(Message, ToolSpec, ToolCall) ↔ Responses API 형식 변환
- 플랜 경로의 요청 규칙: store=false, stream=true. temperature·top_p 등은 보내지 않는다 (플랜 경로가 거절한다)
- 스트림(SSE)을 끝(response.completed)까지 받아 답 하나로 모은다. 윗 레이어에는 스트리밍이 드러나지 않는다
- 외부 에러를 llm/exceptions.py 의 내부 예외로 변환

GPT 내장 기능(내장 web_search, file_search, code_interpreter 등)은 쓰지 않는다. 툴은 우리가 정의한 function tool 만 보낸다.
나중에 로컬 LLM 으로 되돌릴 수 있게 하기 위해서다 (CLAUDE.md "LLM 공급자 중립").
출처: https://developers.openai.com/siwc/token-sharing-open-source/models-and-inference
"""
import json
import logging
import time

import httpx

from src.llm.chatgpt_auth import ChatGPTAuth
from src.llm.config import ChatGPTSettings
from src.llm.exceptions import LLMAuthError, LLMConnectionError, LLMResponseError
from src.message import Message, ToolCall, ToolSpec

logger = logging.getLogger(__name__)

USAGE_URL = "https://chatgpt.com/settings/usage"
# 플랜 경로는 function tool 을 namespace 로 묶어서 받는다 (preview-limitations). 우리 툴은 전부 이 이름 아래에 둔다.
TOOL_NAMESPACE = "tinker"


def message_to_items(m: Message) -> list[dict]:
    """내부 Message → Responses API 의 input 항목들. 메시지 하나가 항목 여러 개가 될 수 있다."""
    if m.role == "system":
        # 플랜 경로는 system 역할을 거절한다. 같은 자리에 developer 메시지로 보낸다.
        return [{"role": "developer", "content": m.content}]
    if m.role == "tool":
        return [{"type": "function_call_output", "call_id": m.tool_call_id, "output": m.content}]
    items: list[dict] = []
    if m.content or not m.tool_calls:
        items.append({"role": m.role, "content": m.content})
    for tc in m.tool_calls:
        items.append({"type": "function_call", "call_id": tc.id, "namespace": TOOL_NAMESPACE, "name": tc.name, "arguments": tc.arguments})
    return items


def tools_to_json(tools: list[ToolSpec]) -> list[dict]:
    """내부 ToolSpec 목록 → Responses API 의 tools. namespace 하나로 묶는다."""
    return [{
        "type": "namespace",
        "name": TOOL_NAMESPACE,
        "description": "Tinker 가 제공하는 툴",
        "tools": [{"type": "function", "name": t.name, "description": t.description, "parameters": t.parameters} for t in tools],
    }]


def response_to_message(response: dict) -> Message:
    """완료된 response 객체 → 내부 Message. 텍스트는 가공하지 않고 이어 붙인다. reasoning 등 다른 항목은 읽지 않는다."""
    texts: list[str] = []
    calls: list[ToolCall] = []
    for item in response["output"]:
        if item["type"] == "message":
            texts.extend(part["text"] for part in item["content"] if part["type"] == "output_text")
        elif item["type"] == "function_call":
            if not isinstance(item["arguments"], str):
                raise TypeError(f"arguments 가 문자열이 아니다: {item['arguments']!r}")
            calls.append(ToolCall(id=item["call_id"], name=item["name"], arguments=item["arguments"]))
    return Message("assistant", "".join(texts), tuple(calls))


class ChatGPTClient:
    def __init__(self, http: httpx.AsyncClient, settings: ChatGPTSettings, auth: ChatGPTAuth):
        self._http = http
        self._settings = settings
        self._auth = auth

    async def chat(self, messages: list[Message], tools: list[ToolSpec] | None = None) -> Message:
        """LLMClient.chat 구현. 스트림으로 받지만 response.completed 까지 모아서 한 번에 돌려준다."""
        s = self._settings
        payload: dict = {
            "model": s.model,
            "input": [item for m in messages for item in message_to_items(m)],
            "store": False,
            "stream": True,
        }
        if tools:
            payload["tools"] = tools_to_json(tools)
        token = await self._auth.access_token()
        logger.info("LLM 요청: messages=%d", len(messages))
        logger.debug("LLM payload: %s", payload)
        started = time.perf_counter()
        try:
            async with self._http.stream(
                "POST", f"{s.api_base_url}/responses", json=payload, timeout=s.timeout,
                headers={"Authorization": f"Bearer {token}"},
            ) as resp:
                logger.info("LLM 응답: status=%d, %.2fs", resp.status_code, time.perf_counter() - started)
                if resp.status_code != 200:
                    await resp.aread()
                    raise _status_error(resp)
                response = await _read_until_completed(resp)
        except httpx.TransportError as e:  # 연결 실패·타임아웃·스트림 도중 끊김
            raise LLMConnectionError(f"ChatGPT API 에 연결하지 못했다 ({s.api_base_url}): {e!r}") from e

        try:
            reply = response_to_message(response)
        except (KeyError, TypeError) as e:
            raise LLMResponseError(f"응답 형식이 예상과 다르다: {json.dumps(response, ensure_ascii=False)[:200]}") from e
        usage = response.get("usage") or {}
        logger.info("chatgpt 완료 %.2fs tokens in=%s out=%s", time.perf_counter() - started, usage.get("input_tokens"), usage.get("output_tokens"))
        return reply


async def _read_until_completed(resp: httpx.Response) -> dict:
    """SSE 이벤트를 읽어 response.completed 의 response 객체를 돌려준다. 완료 전에 끝나거나 실패 이벤트가 오면 예외."""
    data_lines: list[str] = []
    async for line in resp.aiter_lines():
        if line.startswith("data:"):
            data_lines.append(line[5:].lstrip())
            continue
        if line or not data_lines:  # event:·id: 줄, 주석, 연속 빈 줄
            continue
        data, data_lines = "\n".join(data_lines), []
        if data == "[DONE]":
            break
        try:
            event = json.loads(data)
        except ValueError as e:
            raise LLMResponseError(f"스트림 이벤트가 JSON 이 아니다: {data[:200]}") from e
        kind = event.get("type")
        if kind == "response.completed":
            response = event.get("response")
            if not isinstance(response, dict):
                raise LLMResponseError(f"response.completed 에 response 가 없다: {data[:200]}")
            return response
        if kind in ("response.failed", "response.incomplete", "error"):
            raise LLMResponseError(_event_error(kind, event))
    raise LLMResponseError("스트림이 response.completed 없이 끝났다")


def _event_error(kind: str, event: dict) -> str:
    response = event.get("response") if isinstance(event.get("response"), dict) else {}
    error = response.get("error") or event.get("error") or event
    details = response.get("incomplete_details")
    code = error.get("code") if isinstance(error, dict) else None
    hint = f" 사용량: {USAGE_URL}" if code and "usage" in str(code) else ""
    return f"ChatGPT 응답 실패 ({kind}): code={code} error={error} incomplete={details}{hint}"


def _status_error(resp: httpx.Response) -> Exception:
    """HTTP 오류 상태 → 내부 예외. 401·403 은 로그인·자격 문제라 인증 예외로, 나머지는 응답 예외로 올린다."""
    code = None
    try:
        body = resp.json()
        err = body.get("error") if isinstance(body, dict) else None
        code = err.get("code") if isinstance(err, dict) else None
    except ValueError:
        pass
    detail = f"ChatGPT API 가 HTTP {resp.status_code} 를 돌려줬다: code={code} {resp.text[:200]}"
    if resp.status_code == 429:
        detail += f" 사용량: {USAGE_URL}"
    if resp.status_code in (401, 403):
        return LLMAuthError(detail)
    return LLMResponseError(detail)
