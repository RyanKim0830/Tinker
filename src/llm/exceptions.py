"""llm 모듈 전용 예외.

외부(로컬 LLM 서버, ChatGPT 플랜)에서 난 에러를 httpx 예외 그대로 올리지 않고 이 예외로 바꿔서 올린다.
윗 레이어가 httpx 와 공급자를 몰라도 되게 하기 위해서다.
"""


class LLMError(Exception):
    """llm 모듈에서 올라오는 모든 예외의 부모."""


class LLMConnectionError(LLMError):
    """LLM 서버에 연결하지 못했거나 응답을 기다리다 끊김 (서버 꺼짐, 포트 오류, 타임아웃 등)."""


class LLMResponseError(LLMError):
    """서버에는 닿았지만 응답이 정상이 아님 (HTTP 오류 상태, 예상과 다른 형식, 사용량 한도 등)."""


class LLMAuthError(LLMError):
    """클라우드 공급자에 쓸 인증이 없거나 더 쓸 수 없음 (로그인 안 함, 갱신 실패 등). 다시 로그인해야 한다."""
