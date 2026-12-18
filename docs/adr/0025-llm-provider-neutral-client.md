# ADR-0025: LLM 공급자 분리 — `LLMClient` 계약 + 공급자별 구현 (로컬 LLM / ChatGPT 플랜)

- **Status**: Accepted — 사용자 지시 (2026-12-18). [ADR-0013](0013-no-judgment-in-code.md) 의 "Protocol 을 구현하지 않는다"는 이 ADR 로 대체한다 (실제 구현이 둘이 되어 더는 미리 만든 확장 포인트가 아니다). [ADR-0006](0006-httpx-async-client.md)(httpx 직접 호출, OpenAI SDK 미사용)은 그대로다.
- **Date**: 2026-12-18

## Context

- 지금 PC(Intel Arc GPU, WSL·CUDA 없음)에서는 로컬 llama-server 를 못 띄운다. 개발 기간에는 **ChatGPT 구독 플랜을 API 처럼** 쓰기로 했다. 최종 형태는 "평소 로컬 LLM, 필요할 때 사용자가 클라우드로 수동 전환"이라 로컬을 버리지 않는다.
- 사용자 요구: 두 공급자의 차이에 윗 레이어가 영향·종속을 받지 않게, **기능은 바꾸지 않고 방식만** 바꾼다.
- 공급자 형식이 이미 `llm` 밖으로 새고 있었다: `chat/tools.py` 의 툴 정의가 OpenAI Chat Completions 형식(`{"type":"function","function":{...}}`)이었다. Responses API 는 툴 모양이 다르다.
- 작업 규칙(CLAUDE.md "LLM 공급자 중립"): GPT 내장 기능(내장 web_search, file_search, code_interpreter 등)은 쓰지 않는다.
- ChatGPT 플랜을 쓰는 공식 경로: OpenAI "Sign in with ChatGPT" 의 오픈소스·로컬 앱 경로. 승인·client secret 없이 OAuth(PKCE)로 로그인하고, 받은 토큰으로 공개 Responses API(`POST https://api.openai.com/v1/responses`)를 부른다. Codex 토큰 재사용이나 ChatGPT 내부 API(backend-api) 호출은 쓰지 않는다. 출처: <https://developers.openai.com/siwc/token-sharing-open-source>

## Decision

### 1. 계약은 하나, 공급자 형식은 `src/llm/` 안에만

| 파일 | 역할 |
|---|---|
| `src/message.py` | 공용 형식 `Message`, `ToolCall` + **새로 `ToolSpec`(name, description, parameters=JSON Schema)** |
| `llm/client.py` | `LLMClient` **Protocol**: `async chat(messages, tools: list[ToolSpec] \| None) -> Message`. 기존 서비스 계약 그대로 |
| `llm/local.py` | `LocalClient` — 기존 `llm/client.py` 의 구현을 옮김. OpenAI 호환 Chat Completions 형식 변환. 지금 쓰는 서버는 llama-server 지만 같은 API 를 내주는 다른 로컬 서버(Ollama, LM Studio, vLLM 등)도 주소만 바꿔 붙으므로 서버 이름을 코드 이름에 넣지 않았다 |
| `llm/chatgpt.py` | `ChatGPTClient` — Responses API 형식 변환, SSE 스트림을 `response.completed` 까지 모아 답 하나로 |
| `llm/chatgpt_auth.py` | 로그인 부품(PKCE·인증 URL·ID 토큰 확인), 토큰 파일 저장, 만료 전 갱신(`ChatGPTAuth`) |
| `llm/chatgpt_login.py` | 대화형 로그인: `python -m src.llm.chatgpt_login` (브라우저 + 127.0.0.1 콜백) |
| `llm/config.py` | `LLMSettings.provider`(`LLM_PROVIDER`), `LocalSettings`(기존 `LLM_*` 그대로), `ChatGPTSettings`(`CHATGPT_*`) |
| `llm/dependencies.py` | `build_llm_client` 가 provider 를 보고 구현 하나를 만든다 |
| `llm/exceptions.py` | 새로 `LLMAuthError(LLMError)`: 로그인 없음·갱신 실패·401/403 |

- `chat`(service·tools)은 `LLMClient`·`Message`·`ToolSpec`·`ToolCall` 만 안다. 어느 공급자인지 모른다.
- 기본 공급자는 `local`(이전과 같음). ChatGPT 로 쓰려면 `.env` 에 `LLM_PROVIDER=chatgpt`.
- 로컬 LLM 서버로 보내는 요청 JSON 은 **이전과 글자 하나까지 같다** (`tests/test_app_stack.py` 에 툴 정의 원문을 고정).
- 예외 사슬은 그대로: `LLMAuthError` 는 `LLMError` 라서 서비스가 `ChatFailedError`(502)로 바꾼다. 새 HTTP 상태를 만들지 않았다.

### 2. ChatGPT 플랜 경로의 형식 변환 (전부 `llm/chatgpt.py` 안)

| 내부 | Responses API |
|---|---|
| `Message("system")` | `{"role":"developer"}` 같은 자리에 (플랜 경로는 system 역할을 거절) |
| `Message("user"/"assistant")` | `{"role":..., "content": 텍스트}` |
| `Message("assistant", tool_calls)` | 각 호출을 `{"type":"function_call","call_id","namespace":"tinker","name","arguments"}` |
| `Message("tool")` | `{"type":"function_call_output","call_id","output"}` |
| `ToolSpec` 목록 | `{"type":"namespace","name":"tinker","tools":[{"type":"function",...}]}` 하나로 묶음 (플랜 경로 규칙) |
| 응답 | `response.completed` 의 `output`: `message.output_text` 를 이어 붙여 content, `function_call` 을 `ToolCall` 로. reasoning 항목은 읽지 않음 |

- 항상 `store: false`, `stream: true`. `temperature`·`top_p`·`max_output_tokens`·`previous_response_id` 등은 보내지 않는다(플랜 경로가 거절). 그래서 샘플링 값은 llama-server 설정에만 있다.
- 대화 상태는 서버에 두지 않는다(`store:false`). 매번 이력 전체를 보내는 기존 방식([ADR-0008](0008-in-memory-history.md))과 같다.
- 툴은 우리가 정의한 function tool 만 보낸다. GPT 내장 툴은 보내지 않는다.

### 3. 로그인과 토큰

- 첫 로그인: `client_id=dynamic_agent_client` + `agent_name_hint=Tinker` 로 등록하고, 콜백으로 받은 발급 `client_id`(`oaiapp_…`)를 저장해 이후 재사용한다. 이 PC 식별자 `ext_agent_host_id` 는 `urn:uuid:…` 를 한 번 만들어 계속 쓴다.
- scope: `openid profile email offline_access resource.invoke chatgpt.tokens.use.direct`, `resource=https://api.openai.com/v1`, PKCE S256, 매번 새 state·nonce, redirect 는 `http://127.0.0.1:1455/auth/callback`.
- 토큰 파일: `~/.config/tinker/chatgpt-auth.json`(레포 밖, `CHATGPT_AUTH_FILE`). 임시 파일에 쓰고 바꿔치기한다. 토큰을 로그에 남기지 않는다.
- access token 은 1시간. 만료 60초 전부터는 요청 전에 refresh 로 갱신하고, 바뀐 refresh token 까지 함께 저장한다. 동시 갱신을 `asyncio.Lock` 으로 막는다.
- ID 토큰은 서명 검증 없이 `iss`·`aud`·`exp`·`nonce`·`sub` 만 확인한다. 토큰 엔드포인트에서 TLS 로 직접 받으므로 OIDC Core 3.1.3.7 이 허용한다 (JWT 라이브러리 의존성을 늘리지 않으려고).

## Considered Options

- **설정 하나로 base_url 만 바꾸기** (Chat Completions 호환 엔드포인트로 클라우드 호출): 플랜 경로는 Responses API 만 받는다. 형식이 달라 불가능.
- **OpenAI SDK / LiteLLM 같은 다중 공급자 라이브러리**: 형식 변환이 라이브러리 안에 숨고, 로컬 llama-server 확장 필드(`top_k`)와 플랜 경로 규칙(금지 필드, namespace 툴) 처리가 우리 손을 떠난다. ADR-0006 과 같은 이유로 안 씀.
- **툴 정의를 OpenAI Chat Completions 형식 그대로 두고 ChatGPT 구현이 다시 변환**: 비즈니스 레이어가 한 공급자의 형식을 계속 알게 된다. 공용 `ToolSpec` 으로 바꿨다.
- **추상 기반 클래스(ABC) 상속**: 구현이 상속할 필요가 없고 테스트 대역(FakeLLM)도 그대로 쓰려고 구조적 타입인 `Protocol` 을 택했다.
- **Codex 의 로그인 토큰 재사용, chatgpt.com backend-api 호출**: 약관상 허용되지 않는 경로라 제외.

## Consequences

- 공급자를 바꾸려면 `.env` 의 `LLM_PROVIDER` 하나만 바꾼다. 로컬 LLM 으로 돌아갈 때 `chat` 코드는 안 바뀐다.
- 새 공급자를 더하려면 `llm/` 에 구현 하나와 `build_llm_client` 의 분기 하나를 더한다.
- `from src.llm.client import LLMClient` 로 구현을 만들던 코드는 깨진다 → `LocalClient`. 이 레포 안의 테스트를 같은 변경에서 고쳤다.
- 플랜 경로는 미리보기라 형식이 바뀔 수 있다. 문서에 JSON 예시가 없던 namespace 툴·function_call 왕복은 실제 호출로 확인했고 `pytest -m chatgpt` 로 다시 확인할 수 있다.
- ChatGPT Plus 의 5시간 사용 한도는 다른 앱과 공유된다. 한도에 걸리면 429/`response.failed` → `LLMResponseError` → 502 이고, 로그에 사용량 페이지 주소가 남는다.

## Revisit when

- 로컬 LLM 으로 돌아가거나, 로컬과 클라우드를 대화 중에 사용자가 바꾸는 기능을 만들 때 (지금은 서버 시작 때 설정으로만 고른다).
- 플랜 경로의 형식이 바뀌어 `pytest -m chatgpt` 가 실패할 때.
- 스트리밍을 `/chat` 까지 올릴 때(O-08): `LLMClient.chat` 의 계약이 바뀐다.
