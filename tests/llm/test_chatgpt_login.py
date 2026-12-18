"""llm/chatgpt_login.py 의 콜백 수신 테스트. 브라우저 대신 httpx 로 실제 로컬 포트에 요청한다."""
import asyncio
import socket

import httpx

from src.llm.chatgpt_login import wait_for_callback


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


async def test_callback_returns_query_and_ignores_other_paths():
    port = free_port()
    waiting = asyncio.create_task(wait_for_callback(port))
    await asyncio.sleep(0.05)
    async with httpx.AsyncClient() as http:
        assert (await http.get(f"http://127.0.0.1:{port}/favicon.ico")).status_code == 404
        r = await http.get(f"http://127.0.0.1:{port}/auth/callback", params={"code": "c1", "state": "s1", "client_id": "oaiapp_1"})
    assert r.status_code == 200
    assert await asyncio.wait_for(waiting, 5) == {"code": "c1", "state": "s1", "client_id": "oaiapp_1"}
