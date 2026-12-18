"""llm/chatgpt_auth.py 단위 테스트 (인프라 레이어).

실제 OpenAI 인증 서버 없이: 로그인 URL 만들기, PKCE, ID 토큰 확인, 토큰 저장·갱신을 본다.
"""
import base64
import hashlib
import json
from datetime import datetime, timezone
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from src.llm import chatgpt_auth as auth
from src.llm.config import ChatGPTSettings
from src.llm.exceptions import LLMAuthError, LLMConnectionError

S = ChatGPTSettings(_env_file=None)
NOW = 1_800_000_000.0


def query(url: str) -> dict[str, str]:
    return {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}


def jwt(claims: dict) -> str:
    enc = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).rstrip(b"=").decode()  # noqa: E731
    return f"{enc({'alg': 'RS256'})}.{enc(claims)}.sig"


def record(**over) -> dict:
    base = {
        "issuer": "https://auth.openai.com", "subject": "user-1", "email": "a@b.c", "client_id": "oaiapp_1",
        "ext_agent_host_id": "urn:uuid:h", "id_token": "id", "access_token": "old-access", "refresh_token": "old-refresh",
        "token_type": "Bearer", "expires_in": 3600, "scopes": sorted(auth.PLAN_SCOPES.split() + auth.IDENTITY_SCOPES.split()),
        "saved_at": datetime.fromtimestamp(NOW, timezone.utc).isoformat(),
    }
    return {**base, **over}


# ---------- 로그인 요청 ----------

def test_pkce_challenge_is_s256_of_verifier():
    verifier, challenge = auth.make_pkce()
    expected = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    assert challenge == expected and "=" not in challenge and 43 <= len(verifier) <= 128


def test_redirect_uri_is_loopback_ip_not_localhost():
    assert auth.redirect_uri(1455) == "http://127.0.0.1:1455/auth/callback"


def test_first_registration_url():
    url = auth.authorize_url(S, client_id=None, host_id="urn:uuid:h", redirect="http://127.0.0.1:1455/auth/callback",
                             state="st", nonce="no", code_challenge="ch", id_token_hint="ignored")
    assert url.startswith("https://auth.openai.com/api/accounts/authorize?")
    q = query(url)
    assert q["client_id"] == "dynamic_agent_client" and q["agent_name_hint"] == "Tinker"
    assert q["scope"] == "openid profile email offline_access resource.invoke chatgpt.tokens.use.direct"
    assert (q["resource"], q["code_challenge_method"], q["response_type"]) == ("https://api.openai.com/v1", "S256", "code")
    assert (q["state"], q["nonce"], q["code_challenge"], q["ext_agent_host_id"]) == ("st", "no", "ch", "urn:uuid:h")
    assert "id_token_hint" not in q


def test_reauthorization_url_reuses_client_id_without_name_hint():
    q = query(auth.authorize_url(S, client_id="oaiapp_1", host_id="urn:uuid:h", redirect="r", state="s", nonce="n",
                                 code_challenge="c", id_token_hint="idt"))
    assert q["client_id"] == "oaiapp_1" and "agent_name_hint" not in q
    assert q["id_token_hint"] == "idt" and q["ext_agent_host_id"] == "urn:uuid:h"


# ---------- ID 토큰 ----------

GOOD = {"iss": "https://auth.openai.com", "aud": "oaiapp_1", "exp": NOW + 60, "nonce": "n", "sub": "user-1"}


def test_valid_id_token_passes():
    claims = auth.decode_id_token(jwt(GOOD))
    auth.validate_id_token(claims, issuer="https://auth.openai.com", client_id="oaiapp_1", nonce="n", now=NOW)


@pytest.mark.parametrize("bad", [{"iss": "https://evil"}, {"aud": "other"}, {"exp": NOW - 1}, {"nonce": "x"}, {"sub": ""}])
def test_invalid_id_token_is_rejected(bad):
    with pytest.raises(LLMAuthError):
        auth.validate_id_token({**GOOD, **bad}, issuer="https://auth.openai.com", client_id="oaiapp_1", nonce="n", now=NOW)


def test_audience_may_be_a_list():
    auth.validate_id_token({**GOOD, "aud": ["x", "oaiapp_1"]}, issuer="https://auth.openai.com", client_id="oaiapp_1", nonce="n", now=NOW)


def test_malformed_id_token_is_auth_error():
    with pytest.raises(LLMAuthError):
        auth.decode_id_token("not-a-jwt")


# ---------- 저장 ----------

def test_store_round_trip_and_missing_file(tmp_path):
    store = auth.CredentialStore(tmp_path / "sub" / "auth.json")
    assert store.load() is None
    store.save(record())
    assert store.load() == record()
    assert not (tmp_path / "sub" / "auth.tmp").exists()  # 임시 파일은 남지 않는다


def test_corrupt_store_is_auth_error(tmp_path):
    (tmp_path / "auth.json").write_text("{oops", encoding="utf-8")
    with pytest.raises(LLMAuthError):
        auth.CredentialStore(tmp_path / "auth.json").load()


# ---------- access token 과 갱신 ----------

def make_auth(tmp_path, handler, rec: dict | None, now: float):
    store = auth.CredentialStore(tmp_path / "auth.json")
    if rec is not None:
        store.save(rec)
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return auth.ChatGPTAuth(http, S, store, clock=lambda: now), store


def no_network(req):
    raise AssertionError("네트워크를 쓰면 안 된다")


async def test_fresh_token_is_used_without_refresh(tmp_path):
    a, _ = make_auth(tmp_path, no_network, record(), NOW + 100)
    assert await a.access_token() == "old-access"


async def test_not_logged_in_is_auth_error(tmp_path):
    a, _ = make_auth(tmp_path, no_network, None, NOW)
    with pytest.raises(LLMAuthError, match="chatgpt_login"):
        await a.access_token()


async def test_missing_plan_scope_is_auth_error(tmp_path):
    a, _ = make_auth(tmp_path, no_network, record(scopes=["openid", "email"]), NOW)
    with pytest.raises(LLMAuthError, match="chatgpt.tokens.use.direct"):
        await a.access_token()


async def test_expiring_token_is_refreshed_and_rotation_is_saved(tmp_path):
    seen = {}

    def handler(req: httpx.Request) -> httpx.Response:
        seen["url"], seen["form"] = str(req.url), dict(parse_qs(req.content.decode()))
        return httpx.Response(200, json={"access_token": "new-access", "refresh_token": "new-refresh", "expires_in": 3600,
                                         "token_type": "Bearer", "scope": "openid email chatgpt.tokens.use.direct"})

    later = NOW + 3600 - auth.REFRESH_MARGIN + 1  # 만료까지 margin 보다 적게 남음
    a, store = make_auth(tmp_path, handler, record(), later)
    assert await a.access_token() == "new-access"
    assert seen["url"] == "https://auth.openai.com/api/accounts/oauth/token"
    assert seen["form"] == {"grant_type": ["refresh_token"], "client_id": ["oaiapp_1"], "refresh_token": ["old-refresh"],
                            "resource": ["https://api.openai.com/v1"]}
    saved = store.load()
    assert (saved["access_token"], saved["refresh_token"]) == ("new-access", "new-refresh")
    assert saved["scopes"] == ["chatgpt.tokens.use.direct", "email", "openid"]
    assert auth.expires_at(saved) == pytest.approx(later + 3600)
    assert saved["subject"] == "user-1" and saved["id_token"] == "id"  # 갱신 응답에 없는 값은 유지


async def test_refresh_rejected_is_auth_error_and_keeps_credentials(tmp_path):
    a, store = make_auth(tmp_path, lambda req: httpx.Response(400, json={"error": "refresh_token_reused"}), record(), NOW + 4000)
    with pytest.raises(LLMAuthError, match="refresh_token_reused"):
        await a.access_token()
    assert store.load() == record()  # 지우지 않는다 (다시 로그인하면 덮어쓴다)


async def test_refresh_network_failure_is_connection_error(tmp_path):
    def handler(req):
        raise httpx.ConnectError("down")

    a, _ = make_auth(tmp_path, handler, record(), NOW + 4000)
    with pytest.raises(LLMConnectionError):
        await a.access_token()


def test_token_response_without_access_token_is_auth_error():
    with pytest.raises(LLMAuthError):
        auth.apply_token_response(record(), {"expires_in": 3600}, NOW)
