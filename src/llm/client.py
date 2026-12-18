"""LLM 클라이언트 계약 (인프라 레이어의 입구).

윗 레이어(chat)는 이 계약만 안다. 어느 공급자(로컬 LLM 서버, ChatGPT 플랜 등)와 통신하는지,
그 공급자의 요청·응답 형식이 무엇인지는 각 구현이 안에 가둔다.

구현:
- llm/local.py         LocalClient        — 로컬 LLM 서버 (OpenAI 호환 Chat Completions. 지금은 llama-server)
- llm/chatgpt.py       ChatGPTClient      — ChatGPT 구독 플랜 (Sign in with ChatGPT + Responses API)

어느 구현을 쓸지는 llm/dependencies.py 가 설정(LLM_PROVIDER)을 보고 정한다.
"""
from typing import Protocol

from src.message import Message, ToolSpec


class LLMClient(Protocol):
    async def chat(self, messages: list[Message], tools: list[ToolSpec] | None = None) -> Message:
        """메시지 목록을 보내고 어시스턴트 답(Message)을 돌려준다. 답 전체를 한 번에 돌려준다.

        tools 가 None 이거나 비어 있으면 툴 없이 답하게 한다.
        툴 호출이 오면 돌려주는 Message 의 tool_calls 에 담긴다 (이때 content 는 비어 있을 수 있다).
        content 는 가공(제거·추정)하지 않고 그대로 돌려준다.
        실패는 llm/exceptions.py 의 예외로만 올린다 (LLMConnectionError / LLMResponseError / LLMAuthError).
        """
        ...
