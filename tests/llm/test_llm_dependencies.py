"""llm/dependencies.py 단위 테스트: 설정에 따라 구현을 고르고, 클라이언트를 프로세스에서 하나만 만들어 공유하고, 닫으면 비우는지 본다."""
import httpx

from src.llm import dependencies
from src.llm.chatgpt import ChatGPTClient
from src.llm.config import LLMSettings
from src.llm.local import LocalClient


async def test_get_llm_client_is_shared_and_close_resets():
    await dependencies.close_llm_client()
    first = dependencies.get_llm_client()
    assert dependencies.get_llm_client() is first  # 프로세스 안에서 하나를 공유
    await dependencies.close_llm_client()
    assert dependencies.get_llm_client() is not first  # 닫으면 다음 호출 때 새로 만든다
    await dependencies.close_llm_client()


async def test_provider_setting_selects_implementation():
    async with httpx.AsyncClient() as http:
        assert isinstance(dependencies.build_llm_client(http, LLMSettings(_env_file=None)), LocalClient)  # 기본은 로컬
        assert isinstance(dependencies.build_llm_client(http, LLMSettings(_env_file=None, provider="chatgpt")), ChatGPTClient)
