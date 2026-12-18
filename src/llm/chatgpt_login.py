"""ChatGPT 플랜 로그인 (터미널에서 한 번 실행하는 대화형 절차).

사용:
  python -m src.llm.chatgpt_login          브라우저로 "Sign in with ChatGPT" 로그인 → 토큰 저장 → 쓸 수 있는 모델 출력
  python -m src.llm.chatgpt_login models   저장된 로그인으로 쓸 수 있는 모델 목록만 출력

로그인 결과는 CHATGPT_AUTH_FILE(기본 ~/.config/tinker/chatgpt-auth.json)에 저장되고, 서버는 그 파일을 읽어 쓴다.
쓰려면 .env 에 LLM_PROVIDER=chatgpt 를 넣는다. 첫 로그인은 앱 등록(이름 확인·권한 승인) 화면이 나온다.
"""
import asyncio
import secrets
import sys
import time
import webbrowser
from urllib.parse import parse_qs, urlsplit

import httpx

from src.llm import chatgpt_auth as auth
from src.llm.config import ChatGPTSettings
from src.llm.exceptions import LLMError

PAGE = "<!doctype html><meta charset=utf-8><title>Tinker</title><p>{}</p>"


async def wait_for_callback(port: int) -> dict[str, str]:
    """127.0.0.1:port 에서 /auth/callback 요청 하나를 기다려 쿼리 파라미터를 돌려준다. 다른 경로(favicon 등)는 404."""
    got: asyncio.Future[dict[str, str]] = asyncio.get_running_loop().create_future()

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            request_line = (await reader.readline()).decode("latin-1")
            while (await reader.readline()) not in (b"\r\n", b"\n", b""):  # 헤더는 읽고 버린다
                pass
            parts = request_line.split()
            url = urlsplit(parts[1]) if len(parts) >= 2 else None
            if url is None or url.path != auth.CALLBACK_PATH:
                writer.write(b"HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
                return
            body = PAGE.format("로그인 응답을 받았다. 이 창을 닫고 터미널로 돌아가면 된다.").encode()
            writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: text/html; charset=utf-8\r\n"
                         + f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n".encode() + body)
            if not got.done():
                got.set_result({k: v[0] for k, v in parse_qs(url.query).items()})
        finally:
            await writer.drain()
            writer.close()

    # 브라우저를 열기 전에 먼저 듣고 있어야 한다.
    server = await asyncio.start_server(handle, "127.0.0.1", port)
    async with server:
        return await got


async def login(s: ChatGPTSettings) -> None:
    store = auth.CredentialStore(s.auth_file)
    record = store.load() or {}
    if not record.get("ext_agent_host_id"):
        record = {**record, "ext_agent_host_id": auth.new_host_id()}
        store.save(record)  # 첫 로그인 전에 정하고 이후 계속 같은 값을 쓴다
    client_id = record.get("client_id")  # 없으면 첫 등록
    verifier, challenge = auth.make_pkce()
    state, nonce = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    redirect = auth.redirect_uri(s.callback_port)
    url = auth.authorize_url(
        s, client_id=client_id, host_id=record["ext_agent_host_id"], redirect=redirect,
        state=state, nonce=nonce, code_challenge=challenge, id_token_hint=record.get("id_token"),
    )

    callback = asyncio.create_task(wait_for_callback(s.callback_port))
    await asyncio.sleep(0)  # 서버가 먼저 열리게 한 번 양보한다
    print("브라우저에서 'Continue with ChatGPT' 로그인을 진행한다. 브라우저가 안 열리면 아래 주소를 직접 연다:")
    print(url)
    webbrowser.open(url)
    params = await callback

    if params.get("state") != state:
        raise SystemExit("로그인 중단: state 가 요청과 다르다 (다른 로그인 응답이 섞였을 수 있다)")
    if "error" in params:
        raise SystemExit(f"로그인 중단: {params['error']} {params.get('error_description', '')}")
    issued = params.get("client_id")
    if client_id is None and not issued:
        raise SystemExit("로그인 중단: 첫 등록인데 응답에 client_id 가 없다 (등록 미완료)")
    if client_id is not None and issued and issued != client_id:
        raise SystemExit("로그인 중단: 저장된 client_id 와 다른 client_id 가 왔다")
    client_id = client_id or issued

    async with httpx.AsyncClient() as http:
        token = await auth.post_token(http, s, {
            "grant_type": "authorization_code",
            "client_id": client_id,
            "code": params["code"],
            "code_verifier": verifier,
            "redirect_uri": redirect,
            "resource": auth.RESOURCE,
        })
        now = time.time()
        claims = auth.decode_id_token(token.get("id_token", ""))
        auth.validate_id_token(claims, issuer=s.auth_base_url, client_id=client_id, nonce=nonce, now=now)
        record = auth.apply_token_response(
            {**record, "issuer": s.auth_base_url, "subject": claims["sub"], "email": claims.get("email"), "client_id": client_id},
            token, now,
        )
        store.save(record)
        print(f"로그인 완료: {record.get('email')} → {s.auth_file}")
        if auth.PLAN_SCOPE not in record["scopes"]:
            print(f"주의: 플랜 사용 권한({auth.PLAN_SCOPE})이 승인되지 않아 Tinker 가 이 로그인으로 답할 수 없다.")
            return
        print("이 앱은 이제 당신의 ChatGPT 플랜 사용량을 쓴다. 관리: https://chatgpt.com/settings/usage")
        await print_models(http, s)


async def print_models(http: httpx.AsyncClient, s: ChatGPTSettings) -> None:
    token = await auth.ChatGPTAuth(http, s, auth.CredentialStore(s.auth_file)).access_token()
    resp = await http.get(f"{s.api_base_url}/models", headers={"Authorization": f"Bearer {token}"}, timeout=s.timeout)
    resp.raise_for_status()
    models = [m for m in resp.json().get("models", []) if m.get("visibility") == "list"]
    print(f"쓸 수 있는 모델 (CHATGPT_MODEL 에 slug 를 넣는다, 지금 설정: {s.model}):")
    for m in models:
        print(f"  {m.get('slug'):<24} {m.get('display_name', '')}")


async def main(argv: list[str]) -> None:
    s = ChatGPTSettings()
    if argv[1:] == ["models"]:
        async with httpx.AsyncClient() as http:
            await print_models(http, s)
    elif not argv[1:]:
        await login(s)
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    try:
        asyncio.run(main(sys.argv))
    except LLMError as e:
        raise SystemExit(f"실패: {e}")
    except KeyboardInterrupt:
        pass
