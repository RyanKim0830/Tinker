"""llm 모듈의 FastAPI Depends 용 제공자.

설정(LLM_PROVIDER)을 보고 LLMClient 구현 하나를 골라 만든다. 윗 레이어는 어떤 구현인지 모른다.
프로세스 전체에서 AsyncClient 하나를 공유한다. 첫 호출 때 만들고, 서버 종료 시 close_llm_client() 로 닫는다.
구현 파일은 통신만 하고, 객체를 만들어 공유하고 닫는 일은 여기서 한다.
"""
import httpx

from src.llm.chatgpt import ChatGPTClient
from src.llm.chatgpt_auth import ChatGPTAuth, CredentialStore
from src.llm.client import LLMClient
from src.llm.config import ChatGPTSettings, LLMSettings, LocalSettings
from src.llm.local import LocalClient

_client: LLMClient | None = None
_http: httpx.AsyncClient | None = None


def build_llm_client(http: httpx.AsyncClient, settings: LLMSettings) -> LLMClient:
    if settings.provider == "chatgpt":
        s = ChatGPTSettings()
        return ChatGPTClient(http, s, ChatGPTAuth(http, s, CredentialStore(s.auth_file)))
    return LocalClient(http, LocalSettings())


def get_llm_client() -> LLMClient:
    global _client, _http
    if _client is None:
        _http = httpx.AsyncClient()
        _client = build_llm_client(_http, LLMSettings())
    return _client


async def close_llm_client() -> None:
    global _client, _http
    if _http is not None:
        await _http.aclose()
    _client = _http = None
