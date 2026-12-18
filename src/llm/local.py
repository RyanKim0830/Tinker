"""로컬 LLM 클라이언트 (인프라 레이어). LLMClient 계약(llm/client.py)의 로컬 구현.

역할: 로컬 LLM 서버의 OpenAI 호환 API(POST /v1/chat/completions)와 통신한다.
  지금 쓰는 서버는 llama-server 이고, 같은 API 를 내주는 다른 서버(Ollama, LM Studio, vLLM 등)도 주소만 바꿔 붙는다.
- 내부 형식(Message, ToolSpec, ToolCall) ↔ 서버 JSON 형식 변환 (툴 정의 전송, tool_calls 파싱 포함)
- 연결 정보·샘플링 파라미터 관리 (llm/config.py 의 LocalSettings)
- 외부 에러를 llm/exceptions.py 의 내부 예외로 변환
비즈니스 판단(대화 이력 관리, 프롬프트 구성 등)은 하지 않는다.
"""
import logging
import time

import httpx

from src.llm.config import LocalSettings
from src.llm.exceptions import LLMConnectionError, LLMResponseError
from src.message import Message, ToolCall, ToolSpec

logger = logging.getLogger(__name__)


def message_to_json(m: Message) -> dict:
    """내부 Message → 서버 요청의 messages 항목. 툴 관련 필드는 있을 때만 넣는다."""
    d: dict = {"role": m.role, "content": m.content}
    if m.tool_calls:
        d["tool_calls"] = [
            {"id": tc.id, "type": "function", "function": {"name": tc.name, "arguments": tc.arguments}}
            for tc in m.tool_calls
        ]
    if m.tool_call_id is not None:
        d["tool_call_id"] = m.tool_call_id
    return d


def tool_to_json(t: ToolSpec) -> dict:
    """내부 ToolSpec → Chat Completions 의 tools 항목."""
    return {"type": "function", "function": {"name": t.name, "description": t.description, "parameters": t.parameters}}


class LocalClient:
    def __init__(self, http: httpx.AsyncClient, settings: LocalSettings):
        # AsyncClient 는 밖에서 만들어 받는다 (연결 재사용, 테스트에서 가짜 transport 로 교체).
        self._http = http
        self._settings = settings

    async def chat(self, messages: list[Message], tools: list[ToolSpec] | None = None) -> Message:
        """LLMClient.chat 구현. 스트리밍 없이 전체를 한 번에 받는다."""
        s = self._settings
        # 내부 형식 → 서버 요청 JSON. top_k 는 OpenAI 표준에는 없는 확장 필드다 (llama-server·vLLM 등이 받는다).
        payload = {
            "messages": [message_to_json(m) for m in messages],
            "temperature": s.temperature,
            "top_p": s.top_p,
            "top_k": s.top_k,
            "presence_penalty": s.presence_penalty,
            "stream": False,
        }
        if tools:
            payload["tools"] = [tool_to_json(t) for t in tools]
        logger.info("LLM 요청: messages=%d", len(messages))
        logger.debug("LLM payload: %s", payload)
        started = time.perf_counter()
        try:
            resp = await self._http.post(f"{s.base_url}/v1/chat/completions", json=payload, timeout=s.timeout)
        except httpx.TransportError as e:  # 연결 실패·타임아웃·전송 중 끊김
            raise LLMConnectionError(f"로컬 LLM 서버에 연결하지 못했다 ({s.base_url}): {e!r}") from e

        logger.info("LLM 응답: status=%d, %.2fs", resp.status_code, time.perf_counter() - started)

        if resp.status_code != 200:
            raise LLMResponseError(f"로컬 LLM 서버가 HTTP {resp.status_code} 를 돌려줬다: {resp.text[:200]}")

        # 서버 응답 JSON → Message. thinking 은 서버 옵션(--reasoning off)으로 끈 상태라
        # message.content 만 읽는다. 내용을 가공(제거·추정)하지 않는다.
        try:
            body = resp.json()
            choice = body["choices"][0]
            msg = choice["message"]
            # 툴 호출만 하는 응답은 content 가 null 일 수 있다 → 빈 문자열로 둔다.
            content = msg["content"] or ""
            tool_calls = tuple(
                ToolCall(id=tc["id"], name=tc["function"]["name"], arguments=_require_str(tc["function"]["arguments"]))
                for tc in msg.get("tool_calls") or []
            )
        except (ValueError, KeyError, IndexError, TypeError) as e:
            raise LLMResponseError(f"응답 형식이 예상과 다르다: {resp.text[:200]}") from e

        logger.info("local finish_reason=%s timings=%s", choice.get("finish_reason"), body.get("timings"))
        return Message("assistant", content, tool_calls)


def _require_str(value: object) -> str:
    """tool_calls 의 arguments 는 JSON '문자열'이어야 한다. 아니면 응답 형식 오류로 본다."""
    if not isinstance(value, str):
        raise TypeError(f"arguments 가 문자열이 아니다: {value!r}")
    return value
