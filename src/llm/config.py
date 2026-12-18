"""llm 모듈 설정 (인프라 레이어).

어느 공급자를 쓸지(LLMSettings), 공급자별 연결 정보와 파라미터(LocalSettings, ChatGPTSettings)를 한 곳에서 관리한다.
값은 환경변수 또는 .env 에서 읽고, 없으면 아래 기본값을 쓴다.
"""
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class LLMSettings(BaseSettings):
    """공급자 선택. LLM_PROVIDER=local | chatgpt"""

    model_config = SettingsConfigDict(env_prefix="LLM_", env_file=".env", extra="ignore")

    provider: Literal["local", "chatgpt"] = "local"


class LocalSettings(BaseSettings):
    """로컬 LLM 서버 (OpenAI 호환 API, 지금은 llama-server). 공급자 분리 전부터 쓰던 LLM_ 접두사를 그대로 쓴다 (LLM_BASE_URL 등)."""

    model_config = SettingsConfigDict(env_prefix="LLM_", env_file=".env", extra="ignore")

    # 로컬 LLM 서버 주소 (scripts/llama-server*.ps1|sh 가 8080 으로 띄운다)
    base_url: str = "http://localhost:8080"
    # 전체 응답을 한 번에 받으므로 생성이 끝날 때까지 기다리는 시간. 초 단위.
    timeout: float = 120.0

    # Qwen3.6-35B-A3B 모델 카드의 non-thinking 권장 샘플링 값
    # 출처: https://huggingface.co/Qwen/Qwen3.6-35B-A3B#best-practices
    temperature: float = 0.7
    top_p: float = 0.8
    top_k: int = 20
    presence_penalty: float = 1.5


class ChatGPTSettings(BaseSettings):
    """ChatGPT 구독 플랜 (Sign in with ChatGPT, 오픈소스·로컬 앱 경로). 환경변수 접두사 CHATGPT_.

    플랜 경로는 temperature·top_p·max_output_tokens 등을 받지 않으므로 샘플링 값은 두지 않는다.
    출처: https://developers.openai.com/siwc/token-sharing-open-source
    """

    model_config = SettingsConfigDict(env_prefix="CHATGPT_", env_file=".env", extra="ignore")

    # Responses API 에 보낼 모델 slug. 쓸 수 있는 목록: python -m src.llm.chatgpt_login models
    model: str = "gpt-6.2-sol"
    # 스트림 전체(첫 바이트부터 response.completed 까지)가 아니라 연결·읽기 한 번마다의 대기 시간. 초 단위.
    timeout: float = 120.0

    api_base_url: str = "https://api.openai.com/v1"
    auth_base_url: str = "https://auth.openai.com"
    # 로그인 결과(토큰)를 저장하는 파일. 레포 밖에 두어 커밋되지 않게 한다.
    auth_file: Path = Path.home() / ".config" / "tinker" / "chatgpt-auth.json"
    # 로그인 때 브라우저가 돌아올 로컬 포트 (http://127.0.0.1:<port>/auth/callback)
    callback_port: int = 1455
