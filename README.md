# Tinker

혼자 쓰는 개인 비서 AI. **터미널에서 대화가 이어지는 로컬 LLM 챗봇**이고, 필요하면 LLM 이 스스로 **웹 검색 툴을 호출**해 검색 결과(스니펫)를 근거로 답한다 (2단계).
LLM 은 설정(`LLM_PROVIDER`)으로 고른다 ([ADR-0025](docs/adr/0025-llm-provider-neutral-client.md)). 기본은 이 PC 에서 도는 로컬 LLM 이고, 개발 기간에는 **ChatGPT 구독 플랜**을 쓴다(아래 "ChatGPT 플랜으로 실행"). 나머지 코드는 어느 쪽인지 모른다.
로컬 LLM 은 외부 클라우드 API 없이 이 PC 에서 **Qwen3.6-35B-A3B (Q4_K_M GGUF)** 를 돌린다. `--cpu-moe` 로 전문가 가중치는 시스템 RAM 에 두고 나머지는 GPU(6GB)에 적재한다 ([ADR-0017](docs/adr/0017-model-qwen3-6-35b-a3b.md)). 컨텍스트는 128K ([ADR-0018](docs/adr/0018-context-131072.md)). 검색은 로컬 SearXNG 를 쓴다 ([ADR-0019](docs/adr/0019-searxng-web-search.md)).

```mermaid
flowchart LR
    cli["cli.py"] -- "POST /chat :8000" --> api["FastAPI<br/>router → service(툴 루프) → client"]
    api -- "OpenAI 호환 API + tools :8080" --> llama["llama-server (Windows)<br/>Qwen3.6-35B-A3B Q4_K_M"]
    api -- "GET /search?format=json :8888" --> searx["SearXNG (Docker Desktop)"]
```

FastAPI·cli 는 WSL, llama-server 와 SearXNG 는 Windows 에서 연다 ([ADR-0015](docs/adr/0015-llama-server-on-windows.md)). WSL 은 mirrored 네트워킹이라 `localhost` 로 서로 닿는다 ([ADR-0022](docs/adr/0022-wsl-windows-mirrored-networking.md)). WSL 에서 llama-server 를 여는 방식도 남겨 두었다 (아래 "WSL 에서 실행").

## ChatGPT 플랜으로 실행 (개발 기간, 로컬 GPU 불필요)

"Sign in with ChatGPT" 의 오픈소스·로컬 앱 경로로 사용자의 ChatGPT 플랜 사용량을 쓴다 (API 키 아님). GPT 내장 기능(내장 웹 검색 등)은 쓰지 않고, 검색은 그대로 SearXNG + 우리 `web_search` 툴이다.

```powershell
# 최초 1회: 가상환경 (Windows)
python -m venv .venv; .venv\Scripts\python -m pip install -r requirements.txt

# 최초 1회: 로그인 (브라우저가 열린다. 첫 등록은 앱 이름 확인·권한 승인 화면이 나온다)
.venv\Scripts\python -m src.llm.chatgpt_login          # 끝나면 쓸 수 있는 모델 목록을 보여 준다
.venv\Scripts\python -m src.llm.chatgpt_login models   # 모델 목록만 다시 보기

# .env 에 공급자 지정 (모델은 선택, 기본 gpt-6.2-sol)
#   LLM_PROVIDER=chatgpt
#   CHATGPT_MODEL=gpt-6.2-sol

.venv\Scripts\python -m src.main     # 터미널 1: API 서버
.venv\Scripts\python cli.py          # 터미널 2: 대화
```

- 토큰은 `~/.config/tinker/chatgpt-auth.json`(레포 밖, `CHATGPT_AUTH_FILE`)에 저장되고 서버가 1시간마다 자동 갱신한다. 갱신이 실패하면(오래 안 씀 등) 로그인을 다시 한다.
- 사용량은 ChatGPT 의 다른 앱과 공유된다 (Plus 는 5시간 한도). 확인·관리: <https://chatgpt.com/settings/usage>
- 로컬 LLM 으로 돌아가려면 `.env` 에서 `LLM_PROVIDER=local`(또는 줄 삭제)로 바꾸고 아래 "빠른 실행"대로 llama-server 를 띄운다.

## 빠른 실행 — 로컬 LLM (llama-server·SearXNG: Windows, FastAPI·cli: WSL)

사전 조건
- Windows: `bin\cuda12.4\` 에 Windows 용 llama.cpp b11377 (CUDA 12.4 빌드), `models\` 의 모델 파일. 둘 다 git 에 없다. 설치 내용은 [docs/worklog.md](docs/worklog.md).
- Windows: Docker Desktop (SearXNG 용).
- WSL: `%UserProfile%\.wslconfig` 에 `[wsl2]` / `networkingMode=mirrored` ([ADR-0022](docs/adr/0022-wsl-windows-mirrored-networking.md)). 바꿨다면 PowerShell 에서 `wsl --shutdown` 후 WSL 재시작.

```powershell
# 터미널 1 (Windows PowerShell): LLM 서버 (포트 8080)
cd C:\Tinker
.\scripts\llama-server-moe.ps1

# 터미널 2 (Windows PowerShell): 웹 검색 SearXNG (포트 8888, 127.0.0.1 로만 열림)
docker compose -f searxng/compose.yaml up -d      # 종료: docker compose -f searxng/compose.yaml down
```

옵션은 `scripts/llama-server.sh` 와 같다(둘을 같이 고칠 것). 모델은 환경변수 `MODEL` 로 바꾼다 (예: `$env:MODEL = "C:\Tinker\models\Qwen_Qwen3.6-35B-A3B-Q4_K_M.gguf"`). 스크립트 기본 모델은 `Qwen_Qwen3.6-35B-A3B-Q4_K_M.gguf` + `--cpu-moe` 이다. 컨텍스트는 `-c 131072` (128K), KV 캐시는 q8_0 이다 ([ADR-0018](docs/adr/0018-context-131072.md)). 툴 콜링용 `--jinja` 는 이 빌드에서 기본 켜져 있어 따로 안 준다.

SearXNG 확인 (WSL): `curl "http://localhost:8888/search?q=test&format=json"` 에 `results` 가 오면 된다. 안 켜져 있어도 챗은 동작한다 (검색만 "검색 실패"로 LLM 에 전달됨).

```bash
# 최초 1회 (WSL)
uv venv .venv && uv pip install --python .venv/bin/python -r requirements.txt

# 터미널 3 (WSL): API 서버 (포트 8000, 문서: http://localhost:8000/docs)
.venv/bin/python -m src.main

# 터미널 4 (WSL): 대화 (종료: /exit 또는 Ctrl+D)
.venv/bin/python cli.py
```

서버 로그에 라운드별 LLM 응답·툴 호출·검색어·결과 개수·응답 없는 엔진·llama-server timings 가 남는다 (`APP_LOG_LEVEL`, 기본 INFO).
설정 값(환경변수 또는 `.env`): `LLM_PROVIDER`(local | chatgpt), `LLM_*`(로컬 LLM 서버, llm/config.py), `CHATGPT_*`(모델·인증 파일, llm/config.py), `SEARCH_*`(검색 주소·타임아웃·결과 개수, search/config.py), `CHAT_MAX_TOOL_ROUNDS`(LLM 왕복 상한, 기본 2), `APP_*`.

### 대안: WSL 에서 llama-server 실행 (ADR-0014 방식, 그대로 동작)

위 터미널 1 의 llama-server 대신 아래를 쓴다. **둘 다 8080 이라 동시에 띄우지 않는다.** 이 경우 `LLM_BASE_URL` 은 기본값 `http://localhost:8080` 이면 된다. (SearXNG 는 그대로 Docker Desktop 에서.)

```bash
# 터미널 1 (WSL): LLM 서버 (포트 8080)
# 사전 조건: ~/llama.cpp/llama-b11377/ (CUDA 12.8 빌드, 드라이버 570+), models/ 의 모델
scripts/llama-server.sh
```

### 전환 방법

| | Windows 서버 (현재) | WSL 서버 (대안) |
|---|---|---|
| 띄우는 곳 | PowerShell + `scripts\llama-server-moe.ps1` | WSL + `scripts/llama-server.sh` |
| `.env` 의 `LLM_BASE_URL` | 기본값 `http://localhost:8080` (mirrored 네트워킹) | `http://localhost:8080` |
| 모델 경로 | `C:\Tinker\models\...` | `/mnt/c/Tinker/models/...` (스크립트가 계산) |

서버를 재시작하면 대화 이력은 사라진다 (의도된 동작).

## 테스트

```bash
.venv/bin/python -m pytest                  # 서버 없이 (약 8초, 246개)
.venv/bin/python -m pytest -m integration   # llama-server 와 SearXNG 를 띄운 뒤 (13개, 약 40~60초)
.venv/bin/python -m pytest -m chatgpt       # ChatGPT 로그인 후 실제 플랜 호출 (3개, 약 10초, 사용량을 조금 쓴다)
```

## 구조

`src/chat/`(채팅 기능: router · schemas · service(툴 콜링 루프) · tools · config), `src/llm/`(LLM 호출: client=공급자 중립 계약 · local · chatgpt · chatgpt_auth · chatgpt_login · config · exceptions), `src/search/`(웹 검색: client · service · config · exceptions), `src/message.py`(공용 대화·툴 정의 형식), `searxng/`(SearXNG 실행 설정). 의존은 위 → 아래(프레젠테이션 → 비즈니스 → 인프라)로만이고, `llm` 과 `search` 는 서로를 모른다(`chat` 만 둘을 엮는다).

## 문서 (`docs/`)

| 문서 | 내용 |
|---|---|
| [architecture.md](docs/architecture.md) | 구조도(C4, Mermaid), 레이어 규칙, 요청 흐름 |
| [adr/](docs/adr/README.md) | 설계 결정 기록 25개 (왜 이렇게 만들었나) |
| [open-items.md](docs/open-items.md) | 임시 결정과 아직 안 한 것 |
| [testing.md](docs/testing.md) | 테스트 전략과 규칙 |
| [worklog.md](docs/worklog.md) | 단계별 작업 기록과 현재 상태 |
| [documentation-guide.md](docs/documentation-guide.md) | 문서화 방법 조사·채택 이유 |
