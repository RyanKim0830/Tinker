"""실제 ChatGPT 플랜(Responses API)을 대상으로 하는 통합 테스트.

실행:  먼저 python -m src.llm.chatgpt_login 으로 로그인한 뒤  pytest -m chatgpt
기본 실행(pytest)에서는 제외된다 (pytest.ini 의 addopts). 플랜 사용량을 조금 쓴다.

플랜 경로는 미리보기(preview) 단계라 형식이 바뀔 수 있다. 특히 namespace 로 묶은 function tool 과
function_call 왕복은 문서에 JSON 예시가 없어 실제 호출로만 확인할 수 있으므로 여기서 고정해 둔다.
로그인이 없으면 skip 이 아니라 '실패'시킨다 (integration 과 같은 이유).
"""
import json
import re

import httpx
import pytest

from src.chat import tools
from src.llm.chatgpt import ChatGPTClient
from src.llm.chatgpt_auth import ChatGPTAuth, CredentialStore
from src.llm.config import ChatGPTSettings
from src.message import Message

pytestmark = pytest.mark.chatgpt

SETTINGS = ChatGPTSettings()  # .env 의 CHATGPT_MODEL·CHATGPT_AUTH_FILE 을 따른다
SYSTEM = Message("system", "너는 비서다. 한국어로 짧게 답한다.")
HANGUL = re.compile(r"[가-힣]")


@pytest.fixture
async def llm():
    if CredentialStore(SETTINGS.auth_file).load() is None:
        pytest.fail(f"ChatGPT 로그인이 없다 ({SETTINGS.auth_file}). python -m src.llm.chatgpt_login 을 먼저 실행할 것")
    async with httpx.AsyncClient() as http:
        yield ChatGPTClient(http, SETTINGS, ChatGPTAuth(http, SETTINGS, CredentialStore(SETTINGS.auth_file)))


async def test_plain_reply_in_korean(llm):
    reply = await llm.chat([SYSTEM, Message("user", "1+1 은?")])
    assert HANGUL.search(reply.content) and "2" in reply.content and reply.tool_calls == ()


async def test_history_is_remembered(llm):
    reply = await llm.chat([SYSTEM, Message("user", "내 이름은 철수야."), Message("assistant", "반가워, 철수!"), Message("user", "내 이름이 뭐지?")])
    assert "철수" in reply.content


async def test_function_tool_round_trip(llm):
    """우리가 정의한 web_search function tool 을 부르고, 결과를 받아 최종 답을 만든다."""
    question = Message("user", "오늘 서울 날씨를 웹에서 검색해서 알려줘.")
    first = await llm.chat([SYSTEM, question], tools.TOOLS)
    assert first.tool_calls, f"툴을 부르지 않았다: {first.content!r}"
    call = first.tool_calls[0]
    assert call.name == "web_search" and isinstance(json.loads(call.arguments)["query"], str)

    final = await llm.chat([SYSTEM, question, first, Message("tool", "[1] 서울 날씨 (http://w)\n맑음, 최고 3도", tool_call_id=call.id)])
    assert final.tool_calls == () and "3" in final.content
