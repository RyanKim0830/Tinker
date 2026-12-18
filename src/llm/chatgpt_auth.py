"""ChatGPT 플랜 인증 (인프라 레이어). "Sign in with ChatGPT" 오픈소스·로컬 앱 경로.

역할:
- OAuth 2.0 Authorization Code + PKCE(S256) 요청 만들기, 코드 → 토큰 교환, ID 토큰 확인
- 토큰을 로컬 파일에 저장·읽기, 만료 전에 refresh_token 으로 갱신 (갱신 때마다 refresh_token 도 바뀐다)
- 인증 실패를 llm/exceptions.py 의 예외로 변환

브라우저를 여는 대화형 로그인 절차는 llm/chatgpt_login.py 가 한다. 여기서는 그 절차의 부품과
요청마다 쓸 access token 을 내주는 일(ChatGPTAuth)만 한다.
출처: https://developers.openai.com/siwc/token-sharing-open-source/sign-in
"""
import asyncio
import base64
import hashlib
import json
import logging
import os
import secrets
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode

import httpx

from src.llm.config import ChatGPTSettings
from src.llm.exceptions import LLMAuthError, LLMConnectionError

logger = logging.getLogger(__name__)

APP_NAME = "Tinker"  # 첫 등록 때 agent_name_hint 로 보낸다 (설치마다 같은 이름)
DYNAMIC_CLIENT_ID = "dynamic_agent_client"  # 첫 등록 때만 쓰는 client_id. 저장하지 않는다.
RESOURCE = "https://api.openai.com/v1"
IDENTITY_SCOPES = "openid profile email"
PLAN_SCOPES = "offline_access resource.invoke chatgpt.tokens.use.direct"
PLAN_SCOPE = "chatgpt.tokens.use.direct"  # 이게 승인되지 않았으면 플랜으로 추론하지 않는다
CALLBACK_PATH = "/auth/callback"
# 만료 직전 토큰으로 요청하다 끊기지 않게, 이만큼 남았을 때 미리 갱신한다. 초 단위.
REFRESH_MARGIN = 60.0


# ---------- 로그인 요청 만들기 ----------

def make_pkce() -> tuple[str, str]:
    """(code_verifier, code_challenge). challenge = base64url(SHA-256(verifier)), 패딩 없음."""
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


def redirect_uri(port: int) -> str:
    # localhost 가 아니라 127.0.0.1 이어야 한다. 교환 요청에도 글자 하나까지 같은 값을 보낸다.
    return f"http://127.0.0.1:{port}{CALLBACK_PATH}"


def new_host_id() -> str:
    """이 PC 를 나타내는 불투명 식별자. 첫 로그인 전에 한 번 만들고 계속 같은 값을 쓴다."""
    return f"urn:uuid:{uuid.uuid4()}"


def authorize_url(
    s: ChatGPTSettings,
    *,
    client_id: str | None,
    host_id: str,
    redirect: str,
    state: str,
    nonce: str,
    code_challenge: str,
    id_token_hint: str | None = None,
) -> str:
    """브라우저로 열 인증 URL. client_id 가 None 이면 첫 등록(dynamic_agent_client + agent_name_hint)."""
    params = {
        "client_id": client_id or DYNAMIC_CLIENT_ID,
        "response_type": "code",
        "redirect_uri": redirect,
        "scope": f"{IDENTITY_SCOPES} {PLAN_SCOPES}",
        "resource": RESOURCE,
        "state": state,
        "nonce": nonce,
        "code_challenge": code_challenge,
        "code_challenge_method": "S256",
        "ext_agent_host_id": host_id,
    }
    if client_id is None:
        params["agent_name_hint"] = APP_NAME
    elif id_token_hint:
        params["id_token_hint"] = id_token_hint  # 계정 선택 화면을 건너뛴다
    return f"{s.auth_base_url}/api/accounts/authorize?{urlencode(params)}"


# ---------- 토큰 ----------

def decode_id_token(id_token: str) -> dict:
    """ID 토큰(JWT)의 payload 를 읽는다. 서명은 검증하지 않는다.

    토큰을 TLS 로 토큰 엔드포인트에서 직접 받으므로 OIDC Core 3.1.3.7 에 따라 TLS 서버 검증으로 발급자 확인을 대신한다.
    대신 iss·aud·exp·nonce 는 validate_id_token 이 확인한다.
    """
    try:
        payload = id_token.split(".")[1]
        return json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    except (IndexError, ValueError) as e:
        raise LLMAuthError("ID 토큰 형식이 예상과 다르다") from e


def validate_id_token(claims: dict, *, issuer: str, client_id: str, nonce: str | None, now: float) -> None:
    aud = claims.get("aud")
    auds = aud if isinstance(aud, list) else [aud]
    if claims.get("iss") != issuer:
        raise LLMAuthError(f"ID 토큰 발급자가 다르다: {claims.get('iss')!r}")
    if client_id not in auds:
        raise LLMAuthError("ID 토큰 aud 가 client_id 와 다르다")
    if not isinstance(claims.get("exp"), (int, float)) or claims["exp"] <= now:
        raise LLMAuthError("ID 토큰이 만료됐다")
    if nonce is not None and claims.get("nonce") != nonce:
        raise LLMAuthError("ID 토큰 nonce 가 로그인 요청과 다르다")
    if not claims.get("sub"):
        raise LLMAuthError("ID 토큰에 sub 가 없다")


def _scopes(token_response: dict) -> list[str]:
    return sorted(str(token_response.get("scope", "")).split())


def apply_token_response(record: dict, token_response: dict, now: float) -> dict:
    """토큰 응답을 저장 레코드에 반영한다. access token·만료·scope·refresh token 을 함께 바꾼다."""
    try:
        updated = {
            **record,
            "access_token": token_response["access_token"],
            # 갱신 응답에 refresh_token 이 없으면 쓰던 것을 유지한다.
            "refresh_token": token_response.get("refresh_token") or record["refresh_token"],
            "token_type": token_response.get("token_type", "Bearer"),
            "expires_in": int(token_response["expires_in"]),
            "scopes": _scopes(token_response) or record.get("scopes", []),
            "saved_at": datetime.fromtimestamp(now, timezone.utc).isoformat(),
        }
    except (KeyError, TypeError, ValueError) as e:
        raise LLMAuthError(f"토큰 응답 형식이 예상과 다르다 (필드: {sorted(token_response)})") from e
    if token_response.get("id_token"):
        updated["id_token"] = token_response["id_token"]
    return updated


def expires_at(record: dict) -> float:
    return datetime.fromisoformat(record["saved_at"]).timestamp() + float(record["expires_in"])


async def post_token(http: httpx.AsyncClient, s: ChatGPTSettings, form: dict) -> dict:
    """토큰 엔드포인트에 form 으로 POST. 공개 클라이언트라 client secret·Authorization 헤더가 없다."""
    try:
        resp = await http.post(f"{s.auth_base_url}/api/accounts/oauth/token", data=form, timeout=s.timeout)
    except httpx.TransportError as e:
        raise LLMConnectionError(f"ChatGPT 인증 서버에 연결하지 못했다: {e!r}") from e
    if resp.status_code != 200:
        # 본문에는 토큰이 없다(실패 응답). 오류 코드만 남긴다.
        raise LLMAuthError(f"토큰 요청 실패 HTTP {resp.status_code}: {_error_code(resp)}. 다시 로그인할 것: python -m src.llm.chatgpt_login")
    try:
        return resp.json()
    except ValueError as e:
        raise LLMAuthError("토큰 응답이 JSON 이 아니다") from e


def _error_code(resp: httpx.Response) -> str:
    try:
        body = resp.json()
    except ValueError:
        return resp.text[:200]
    err = body.get("error") if isinstance(body, dict) else None
    if isinstance(err, dict):
        return str(err.get("code") or err.get("message"))
    return str(err or body)[:200]


# ---------- 저장 ----------

class CredentialStore:
    """로그인 결과 레코드 하나를 JSON 파일로 저장한다. 토큰을 로그에 남기지 않는다.

    레코드 키: issuer, subject, email, client_id, ext_agent_host_id, id_token, access_token, refresh_token,
              token_type, expires_in, scopes, saved_at (문서의 예시 레코드와 같다)
    """

    def __init__(self, path: Path):
        self.path = path

    def load(self) -> dict | None:
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None
        except ValueError as e:
            raise LLMAuthError(f"인증 파일이 깨졌다: {self.path}") from e

    def save(self, record: dict) -> None:
        # 임시 파일에 쓴 뒤 바꿔치기한다: 쓰다가 죽어도 이전 파일이 남는다.
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
        os.chmod(tmp, 0o600)  # Unix 에서 소유자만 읽기. Windows 에서는 읽기 전용 여부만 바뀐다.
        os.replace(tmp, self.path)


# ---------- 요청마다 쓰는 access token ----------

class ChatGPTAuth:
    """저장된 로그인으로 access token 을 내준다. 만료가 가까우면 먼저 갱신해서 저장한다."""

    def __init__(self, http: httpx.AsyncClient, settings: ChatGPTSettings, store: CredentialStore, clock=time.time):
        self._http = http
        self._settings = settings
        self._store = store
        self._clock = clock
        # 갱신할 때마다 refresh_token 이 바뀌므로 동시에 두 번 갱신하면 안 된다.
        self._lock = asyncio.Lock()

    async def access_token(self) -> str:
        async with self._lock:
            record = self._store.load()
            if not record or not record.get("access_token"):
                raise LLMAuthError(f"ChatGPT 로그인이 필요하다: python -m src.llm.chatgpt_login (인증 파일: {self._store.path})")
            if PLAN_SCOPE not in record.get("scopes", []):
                raise LLMAuthError("ChatGPT 플랜 사용 권한(chatgpt.tokens.use.direct)이 승인되지 않았다. 다시 로그인할 것")
            if expires_at(record) - self._clock() <= REFRESH_MARGIN:
                record = await self._refresh(record)
            return record["access_token"]

    async def _refresh(self, record: dict) -> dict:
        logger.info("ChatGPT access token 갱신")
        token = await post_token(self._http, self._settings, {
            "grant_type": "refresh_token",
            "client_id": record["client_id"],  # 발급받은 client_id (dynamic_agent_client 가 아님)
            "refresh_token": record["refresh_token"],
            "resource": RESOURCE,
        })
        record = apply_token_response(record, token, self._clock())
        self._store.save(record)
        return record
