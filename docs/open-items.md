# 미결사항과 임시 결정

구현 중 정해지지 않은 문제를 업계에서 통상 쓰는 방법으로 정하고 진행한 기록이다. 항목마다 **무엇을 / 왜 / 다른 선택지 / 다시 볼 조건**을 적는다.
상태: `임시결정`(구현했음, 사용자 검토 대기) · `제외`(지시서가 이번에 안 하기로 함, 구현 안 함) · `확인대기`(실서버에서 아직 확인 못 함) · `해결됨`.
확정된 결정은 여기가 아니라 [adr/](adr/) 에 있다.

## A. 구현 중 정한 임시 결정

### O-01 모델 파일은 `models/` 로 복사, 원본 유지 — `임시결정`
- **무엇을**: `Downloads\Qwen3.5-4B-Q5_K_M.gguf` 를 `/mnt/c/Tinker/models/` 로 **복사**했다 (원본은 그대로).
- **왜**: 지시서가 `models/` 폴더에 넣으라고 했고, 사용자 파일을 이동·삭제하는 건 되돌리기 어렵다. 지시서에 적힌 경로가 실제로 존재함을 확인하고 진행했다.
- **다른 선택지**: 이동(디스크 3GB 절약), 심볼릭 링크(NTFS/WSL 에서 불안정).
- **다시 볼 때**: 디스크가 부족하면 `Downloads` 쪽을 지운다 (사용자 판단).

### O-02 llama.cpp 설치 위치와 버전 — `임시결정` · 드라이버 업데이트로 **해결됨**
- **무엇을**: 최신 릴리스 **b11377** 의 Linux CUDA 12.8 빌드를 `~/llama.cpp/llama-b11377/`(WSL 홈, ext4)에 풀었다. 레포 밖이라 git 에 안 들어간다. 스크립트는 `LLAMA_DIR` 환경변수로 위치를 바꿀 수 있다.
- **문제**: 이 PC 의 NVIDIA 드라이버가 546.80(CUDA 12.3)이라 12.8 로 빌드된 커널을 못 읽어 `CUDA error: device kernel image is invalid` 로 죽었다. `GGML_CUDA_PDL=0` 우회도 실패. → 사용자가 드라이버를 업데이트하기로 함. 상세는 [worklog.md](worklog.md).
- **다른 선택지**: Windows CUDA 12.4 빌드를 WSL 에서 `.exe` 로 실행(예비로 `bin/cuda12.4/` 에 받아 둠), Vulkan 빌드(`bin/vulkan/`, 드라이버 무관·느릴 수 있음), 소스 빌드(CUDA toolkit 필요).
- **다시 볼 때**: ~~드라이버 업데이트 후 정상 동작하면 `bin/` 은 지워도 된다~~ → **지우지 않는다.** 2026-10-04 llama-server 를 Windows 에서 실행하기로 해서 `bin/cuda12.4/` 가 실행 파일이 됐다 ([ADR-0015](adr/0015-llama-server-on-windows.md)). 이 항목의 WSL 설치(`~/llama.cpp/`)는 대안으로 유지. `bin/vulkan/` 은 계속 예비.
- 추가: `libgomp1`(OpenMP)이 WSL 에 없어 sudo 없이 `.deb` 에서 라이브러리만 꺼내 같은 폴더에 넣었다. 시스템 패키지는 건드리지 않았다.

### O-03 `-ngl 99` (전 레이어 GPU 적재) — `임시결정` · 확인됨(VRAM 약 3.5GB)
- **무엇을**: 지시서의 옵션 목록에 GPU 적재 옵션이 없어서 `-ngl 99` 를 추가했다.
- **왜**: 이게 없으면 GPU 빌드여도 CPU 로 돌 수 있다. 4B Q5_K_M(약 3GB) + KV 캐시(q8_0, 8192)는 6GB 에 들어갈 것으로 본다.
- **다른 선택지**: llama.cpp 의 `--fit` 자동 조정에 맡김(기본 on 인 것으로 보임), 레이어 수 직접 지정.
- **다시 볼 때**: VRAM 부족 에러가 나거나 다른 프로그램(게임 등)과 GPU 를 같이 쓸 때. 실제 VRAM 사용량은 worklog 에 적는다.

### O-04 샘플링 파라미터 위치 — `임시결정`
→ [ADR-0003](adr/0003-sampling-params-in-client.md). 값은 확정, 위치(클라이언트가 요청마다 전송)만 임시.

### O-05 서비스 예외 계층과 HTTP 상태 매핑 — `임시결정`
- **무엇을**: 서비스가 `LLMConnectionError → ChatUnavailableError → 503`, 그 외 `LLMError → ChatFailedError → 502` 로 한 칸씩 변환해 올린다. 라우터는 `llm` 모듈을 import 하지 않는다.
- **왜**: "레이어 건너뛰기 금지"([ADR-0004](adr/0004-layered-architecture.md))를 지키려면 프레젠테이션이 인프라 예외를 직접 잡으면 안 된다. 503/502 는 "상위 서버 문제"를 나타내는 통상적 상태 코드다.
- **다른 선택지**: 라우터가 `llm.exceptions` 를 직접 잡음(코드는 줄지만 레이어 건너뜀), 전역 exception handler(main.py).
- **다시 볼 때**: 오류 종류가 늘어 예외 클래스가 많아지면 전역 handler 로 모으는 걸 검토.

### O-10 빈 문자열·공백 질문 — `임시결정`
- **무엇을**: `query` 가 `""` 이면 422, **공백만 있는 문자열은 그대로 통과**시킨다.
- **왜**: "코드에 판단을 넣지 않는다"([ADR-0013](adr/0013-no-judgment-in-code.md)). 빈 문자열은 형식 문제(`min_length=1`)지만 공백이 의미 있는지는 판단이다.
- **다른 선택지**: 공백만 있어도 422, 최대 길이 제한.
- **다시 볼 때**: 공백 질문이 LLM 에서 이상 응답을 만들면.

### O-11 타임아웃 값 — `임시결정`
- **무엇을**: 서버→llama-server 120초(`LLM_TIMEOUT`), 서버→SearXNG 15초(`SEARCH_TIMEOUT`), CLI→서버 **450초**(2단계에서 150→450). 읽기 타임아웃도 `LLMConnectionError`/`SearchConnectionError` 로 묶는다.
- **왜**: 스트리밍 없이 전체 응답을 기다리므로 넉넉히 잡았다. CLI 가 서버보다 길어야 서버가 먼저 503 을 줄 수 있다. 한 질문이 서버에서 LLM 최대 2번(각 120초) + 검색 15초라 최악 약 255초 → 450초(지시서 값). LLM·검색 값은 실측이 아니라 **임의값**이다.
- **다시 볼 때**: 실제 응답 시간을 worklog 에 기록한 뒤 조정. 타임아웃과 연결 실패를 구분해야 하면 예외를 나눈다.

### O-12 `.env` 는 커밋하지 않는다 — `임시결정`
- 처음엔 비밀 값이 없어서 커밋하려 했으나, 사용자 지시로 `.gitignore` 에 넣었다. 코드에 기본값이 있어서 `.env` 없이도 동작한다(`LLM_BASE_URL`, `APP_HOST`, `APP_PORT`).
- **다시 볼 때**: 다른 PC 에서 설정 항목을 알아야 하면 `.env.example` 을 둔다.

### O-13 Python 3.12, 프로젝트 안 `.venv` — `임시결정`
- `uv` 가 Python 3.12.14 를 골랐다(시스템은 3.14 도 있음). `.venv/` 는 `/mnt/c`(NTFS) 위라 느릴 수 있다. 의존성 버전은 `requirements.txt` 에 고정.
- **다시 볼 때**: 설치·실행이 체감으로 느리면 venv 를 WSL 홈으로 옮긴다.

### O-14 LLM 클라이언트 싱글턴, 이력은 모듈 전역 — `임시결정`
- `get_llm_client()`(`llm/dependencies.py`)가 프로세스당 `AsyncClient` 하나를 만들어 공유하고 lifespan 종료 때 닫는다. 싱글턴과 종료는 각 패키지의 `dependencies.py` 에 있다([ADR-0024](adr/0024-dependency-providers-module.md)). 이력 리스트는 `chat/dependencies.py` 모듈 전역이며 요청마다 만드는 `ChatService` 가 이를 공유한다.
- **왜**: "인메모리 리스트 하나"(ADR-0008)와 "클라이언트는 Depends 주입"(ADR-0010)을 동시에 만족하는 가장 짧은 구성.
- **다른 선택지**: `ChatService` 자체를 싱글턴(주입한 클라이언트가 고정돼 테스트 교체가 번거롭다), `app.state` 에 보관.
- **다시 볼 때**: 워커가 여러 개가 되거나 이력을 영속화할 때.

### O-15 CLI 동작 — `임시결정`
- 종료는 `/exit` 또는 Ctrl+D(Ctrl+C 도 종료). 빈 입력은 서버에 안 보내고 건너뛴다. 서버 오류가 나도 CLI 는 종료하지 않고 다음 입력을 받는다.
- **다른 선택지**: `exit`/`quit` 문자열(대화 내용과 겹칠 수 있어서 `/` 접두사로 구분).

### O-16 테스트 구성 — `임시결정`
- `pytest.ini` 를 두고 `integration` 마커는 기본 제외. 상세는 [testing.md](testing.md).
- 지시서 디렉토리 구조에는 `pytest.ini` 가 없지만 `pythonpath = .` 설정이 필요해서 추가했다.

### O-17 디렉토리 구조에 없던 것 추가 — `임시결정`
- `scripts/llama-server-moe.ps1`(Windows 서버 실행, 현재), `scripts/llama-server.sh`(WSL 서버 실행, 대안), `bin/`(Windows 바이너리, 현재 llama-server 실행용, git 제외), `models/`(git 제외), `pytest.ini`, `README.md`, `.gitignore`. 지시서가 "임의로 바꾸지 말 것"을 확정된 *결정*에 한정했다고 보고 구조 파일만 더했다. 마음에 안 들면 알려 달라.

### O-19 thinking 이 안 섞이는지 — 확인됨
- `--reasoning off` 옵션은 존재하지만 **효과는 실서버에서 확인했다(2026-10-04, 혼입 없음).** 통합 테스트 `test_reply_has_no_thinking_content` 가 확인한다.

### O-20 `/mnt/c` 에서 모델 로딩 속도 — 확인됨(약 21초, 이동 불필요)
- WSL 에서 NTFS 의 3GB 파일을 읽는 첫 로딩이 느릴 수 있다. 실측 후 worklog 에 기록. 느리면 `~/models` 로 옮기는 것을 검토한다([ADR-0014](adr/0014-wsl-runtime-and-paths.md)).
- Windows 에서 실행하면([ADR-0015](adr/0015-llama-server-on-windows.md)) Windows 가 직접 읽어서 해당 없음 (실측 약 6초, 파일 캐시 영향 가능).

### O-21 WSL(FastAPI) → Windows(llama-server) 연결 방식 — `해결됨`
- **해결(2026-10-05, 사용자 확인)**: WSL **mirrored 네트워킹**(`%UserProfile%\.wslconfig` 의 `networkingMode=mirrored`)으로 해결. WSL 에서 `localhost:8080`(llama-server)·`localhost:8888`(SearXNG)가 닿는 것을 실서버로 확인했다. 코드·`.env` 변경 없음. → [ADR-0022](adr/0022-wsl-windows-mirrored-networking.md).
- 2026-10-04 에 정리했던 선택지(mirrored / NAT+호스트 IP / WSL 복귀)와 NAT 모드의 실측 결과는 [ADR-0015](adr/0015-llama-server-on-windows.md) 에 남아 있다.

### O-22 로깅 방식 — `임시결정` (main 의 ADR-0016 과 합침)
- **경위**: 지시서는 "기존 로깅 방식을 따른다"고 했지만 내가 작업할 때 이 브랜치에는 로깅이 없었다. 그래서 표준 `logging` 을 직접 넣었는데, 같은 시기에 main 쪽(PR #1)에서 같은 방향의 로깅을 먼저 넣었다([ADR-0016](adr/0016-logging.md)). 두 브랜치를 합치며(2026-10-05) **main 의 방식을 기준으로 삼았다**: 각 모듈 `logging.getLogger(__name__)`, `main.py` lifespan 의 `basicConfig`(형식 `%(asctime)s %(levelname)-5s [%(name)s] %(message)s`), `APP_LOG_LEVEL`(기본 INFO), router 의 503/502 에서 traceback 기록, client 의 요청·응답 소요 시간 로그.
- **이 작업이 더한 것**: 라운드별 content·tool_calls 원문(`chat/service.py`), 툴 호출 인자·검색 실패(`chat/tools.py`), 생성된 검색어와 결과 개수(`search/service.py`), 응답 없는 엔진 목록(`search/client.py`), llama-server `finish_reason`·`timings`(`llm/client.py` 의 세 번째 INFO 레코드; main 의 로그 테스트 기대값을 이에 맞게 갱신).
- **다른 선택지**: 파일 로그/회전, JSON 구조화 로그.
- **다시 볼 때**: 로그를 나중에 검색/보관해야 할 때. 라운드별 content 원문을 INFO 로 남기므로 대화 내용이 로그에 들어간다 — 개인용 PC 전제. (ADR-0016 은 DEBUG 에 전체 payload 가 기록된다고 이미 적고 있다.)

### O-23 루프 상한 해석: `max_tool_rounds` 는 LLM 총 호출 횟수 — `임시결정`
- **무엇을**: 지시서의 "LLM 왕복 2회, 상한에 도달하면 마지막 호출은 tools 없이"를 **총 2번 호출하고 2번째는 tools 없이**로 구현했다. 기본값에서 검색은 최대 한 번이고, 잘못된 툴 호출은 다시 시도할 기회 없이 다음 왕복(tools 없음)에서 답하게 된다.
- **왜**: "마지막 호출"이 상한에 도달한 그 호출이라는 가장 문자 그대로의 해석이고, 잘못된 호출도 왕복에 포함된다는 규칙과 맞는다.
- **다른 선택지**: "툴을 쓸 수 있는 왕복 2회 + 마지막 답변 1회"(총 3번). 이 경우 검색 2번 또는 재시도가 가능하다. 설정 `CHAT_MAX_TOOL_ROUNDS=3` 으로 같은 효과의 일부를 낼 수 있다.
- **다시 볼 때**: 한 번 검색으로 부족한 질문이 많거나, 잘못된 호출 뒤에 답이 나빠질 때. 해석이 의도와 다르면 알려 달라. ([ADR-0020](adr/0020-react-loop-rules.md))

### O-24 `arguments` 검증 범위 — `임시결정`
- **무엇을**: "잘못된 툴 호출"에 지시서의 3종(JSON 아님 / `query` 없음 / 미등록 툴) 외에, JSON 이지만 **객체가 아닌 경우**(배열·문자열·null·숫자)와 **`query` 가 문자열이 아닌 경우**도 같은 방식(오류 문자열을 tool 결과로)으로 처리한다. **빈 문자열 `query` 는 판단하지 않고** 그대로 검색에 넘긴다([ADR-0013](adr/0013-no-judgment-in-code.md)).
- **왜**: 형식 위반이지 의미 판단이 아니고, 처리하지 않으면 코드가 예외로 터진다.
- **다른 선택지**: 빈/공백 `query` 도 오류로 취급(판단이 들어간다), 숫자 `query` 를 문자열로 변환(자동 추정이라 금지).
- **다시 볼 때**: 빈 검색어가 SearXNG 에서 이상 응답을 만들면.

### O-25 마지막 왕복(tools 없음)에 `tool_calls` 가 오면 — `임시결정`
- **무엇을**: tools 를 안 줬는데 `tool_calls` 가 오면 실행하지 않고 무시하며, 최종 assistant 메시지에 `tool_calls` 없이 `content` 만 저장하고 경고 로그를 남긴다.
- **왜**: 짝 없는 `tool_calls` 가 이력에 남으면 다음 요청에서 서버가 거절하거나 모델이 혼란스러울 수 있다. 실제로 이 상황이 생기는지는 **확인 못 했다** (정상 동작에서는 안 옴).
- **다른 선택지**: 한 번 더 실행(상한 위반), 502 로 처리.
- **다시 볼 때**: 로그에 이 경고가 보일 때.

### O-26 빈 결과·빈 최종 답 처리 위치 — `임시결정`
- **무엇을**: 검색 결과 0개 → `search/service.py` 가 `"검색 결과가 없다."` 문자열을 돌려준다(예외 아님). 검색 연결/응답 오류 → `search/service.py` 는 `SearchError` 를 올리고 `chat/tools.py` 가 `"검색 실패: ..."` 문자열로 바꾼다(내부 주소·상세는 LLM 에 안 보낸다, 로그에만). 최종 답이 빈 문자열이면 **그대로 이력에 저장**하고 빈 문자열을 돌려준다(경고 로그).
- **왜**: 어떤 문장으로 LLM 에 돌려줄지는 chat 의 책임이고, "결과 없음"은 오류가 아니라 정상 결과라서 search 에서 문자열로 만들었다.
- **다른 선택지**: 0개도 chat 에서 만들기, 빈 답을 이력에서 제외.
- **다시 볼 때**: 빈 답이 후속 대화를 망칠 때.

### O-27 샘플링 값이 Qwen3.6 기준인지 — `해결됨`
- 처음엔 `llm/config.py` 의 샘플링 값이 Qwen3.5 모델 카드 값이라 Qwen3.6 에 맞는지 확인하지 못했다고 적었다. 그 뒤 main 에 먼저 들어간 작업([ADR-0017](adr/0017-model-qwen3-6-35b-a3b.md))에서 **Qwen 공식 모델 카드의 non-thinking 권장값을 확인**했다: `temperature=0.7`, `top_p=0.8`, `top_k=20`, `presence_penalty=1.5` 로 기존 값과 같다(2026-10-05 확인, 출처 주석 반영). 툴 콜링에서도 같은 값을 쓴다.
- **다시 볼 때**: 툴 호출 판단이 불안정하면 툴 콜링용 권장값이 따로 있는지 확인.

### O-28 SearXNG 설정 임시값과 엔진 상태 — `임시결정` · 관찰
- **무엇을**: `searxng/` 위치(루트), `SEARXNG_SECRET` 고정 문자열(compose 에 직접), 이미지 `latest`.
- **관찰(2026-10-05 실측)**: `brave`(Suspended: too many requests)와 `duckduckgo`(CAPTCHA)가 응답하지 않았다. 나머지 엔진에서 결과 20개가 왔고 한국어 검색도 됐다. 어떤 엔진이 결과를 줬는지는 확인하지 않았다. 응답 없는 엔진은 매 검색마다 로그에 남는다.
- **다른 선택지**: `docker/searxng/` 위치, `.env` 로 secret 분리, 이미지 버전 고정, 엔진 명시적 선택.
- **다시 볼 때**: 결과가 부족하거나 엔진이 더 막힐 때(엔진 교체), 포트를 외부에 열 때(secret 교체), 이미지 업데이트로 깨질 때(버전 고정).

### O-29 테스트 파일 이름과 구성 — `임시결정`
- 테스트 디렉터리에 `__init__.py` 가 없어서 같은 이름의 파일이 있으면 pytest 가 충돌한다(`tests/llm/test_client.py` vs 검색용). 그래서 검색 테스트는 `tests/search/test_search_client.py`, `test_search_service.py` 로 접두사를 붙였다. 새 테스트: `tests/chat/test_tools.py`, `tests/test_main.py`, `tests/integration/test_searxng.py`.
- **다른 선택지**: 각 `tests/` 하위에 `__init__.py` 추가(패키지 방식).
- **다시 볼 때**: 이름 충돌이 또 나거나 테스트 폴더가 커질 때.

### O-30 클라이언트의 응답 해석 — `임시결정`
- `llm/client.py`: `content` 가 **null 이면 빈 문자열**(툴 호출만 하는 응답), `content` 키가 **아예 없으면 형식 오류**(`LLMResponseError`, 기존 동작 유지). `tool_calls` 의 `id`·`function.name`·`function.arguments` 가 없거나 `arguments` 가 **문자열이 아니면 형식 오류**. 이때 그 턴은 502 로 끝난다. `arguments` 가 JSON 인지는 여기서 검사하지 않는다(chat 이 잘못된 툴 호출로 처리).
- **왜**: 실서버 응답(`content: ""`, `arguments`: JSON 문자열)과 OpenAI 규격에 맞췄다. 다른 서버 구현이 `arguments` 를 객체로 주는 경우는 대응하지 않았다.
- **다시 볼 때**: 모델/서버 버전을 바꿔 형식이 달라졌을 때.

### O-31 Settings 읽기와 날짜 주입 — `임시결정`
- `get_search_service`·`get_chat_service` 가 요청마다 `SearchSettings()`/`ChatSettings()` 를 만든다(`.env` 를 매번 읽는 작은 비용). `ChatService` 는 오늘 날짜를 `today` 호출 가능 객체로 주입받는다(기본 `date.today`, 테스트에서 고정). 날짜는 시스템 프롬프트에 매 호출마다 ISO 형식(`2026-10-05`)으로 넣는다.
- **다른 선택지**: 모듈 전역 싱글턴으로 설정 보관, 날짜 형식 한국어(`2026년 10월 5일`).
- **다시 볼 때**: 설정 읽기가 느리다고 느껴지거나 날짜 표기를 모델이 헷갈릴 때.

### O-40 ChatGPT 플랜 경로의 툴 형식 — `임시결정` · 실호출 확인
- **무엇을**: function tool 을 `{"type":"namespace","name":"tinker","tools":[...]}` 하나로 묶어 보내고, 이력의 툴 호출은 `function_call`(+`"namespace":"tinker"`)·`function_call_output` 항목으로 보낸다. system 메시지는 같은 자리의 `developer` 메시지로 보낸다.
- **왜**: 플랜 경로 문서(preview-limitations)가 "function tool 은 namespace 로 묶거나 additional_tools 로" 라고만 하고 JSON 예시가 없다. OpenAI SDK 의 `NamespaceTool` 형식을 따랐고 **2026-12-18 실제 호출로 동작을 확인**했다(`gpt-6.2-sol`, 응답의 `name` 은 namespace 없이 `web_search`). system 역할은 플랜 경로가 거절한다고 문서에 있다.
- **다른 선택지**: namespace 없는 평범한 `tools:[{type:function}]`(문서상 미확인), `additional_tools` 입력 항목, system 을 `instructions` 필드로.
- **다시 볼 때**: `pytest -m chatgpt` 가 실패할 때 (미리보기라 형식이 바뀔 수 있다).

### O-41 reasoning 항목을 다음 왕복에 돌려주지 않음 — `임시결정`
- **무엇을**: 응답의 `reasoning` 항목은 읽지 않고 버린다. `store:false` 라 서버에도 안 남으므로, 툴 호출 다음 왕복에서 모델은 앞의 추론을 모른 채 이력(function_call + 결과)만 본다.
- **왜**: 내부 `Message` 에 공급자 전용 데이터를 넣으면 로컬 LLM 과의 중립이 깨진다. 지금 실측에서 `reasoning_tokens` 는 0 이었다.
- **다른 선택지**: `include:["reasoning.encrypted_content"]` 로 받아 다음 요청에 그대로 돌려주기 (Message 에 불투명 필드 추가 필요).
- **다시 볼 때**: 툴 호출 뒤 답의 품질이 눈에 띄게 떨어질 때.

### O-42 ChatGPT 로그인 세부 — `임시결정`
- ID 토큰은 **서명을 검증하지 않고** iss·aud·exp·nonce·sub 만 확인한다 (토큰 엔드포인트에서 TLS 로 직접 받음, OIDC Core 3.1.3.7. JWT 라이브러리 의존성을 늘리지 않으려고).
- access token 은 **만료 60초 전**부터 요청 전에 갱신한다(`REFRESH_MARGIN`). 401 이 와도 자동 재시도·재갱신은 하지 않는다 (→ `LLMAuthError` → 502, 로그에 다시 로그인하라는 안내).
- 갱신이 거절돼도 토큰 파일을 지우지 않는다. 다시 로그인하면 덮어쓴다. 로그아웃(토큰 폐기) 명령은 만들지 않았다 — 필요하면 파일을 지우고 <https://chatgpt.com/settings/usage> 에서 앱 접근을 끊는다.
- 토큰 파일 권한: Unix 에서는 0600. Windows 에서는 `os.chmod` 가 읽기 전용 여부만 바꾸므로 사용자 홈 폴더의 기본 권한에 기댄다.
- 기본 모델 `gpt-6.2-sol` 은 문서 예시에 나온 값이고 2026-12-18 이 계정의 모델 목록에 있었다. 어떤 모델이 좋은지는 판단하지 않았다 (`CHATGPT_MODEL`).
- **다시 볼 때**: 여러 PC·여러 계정에서 쓰게 될 때, 토큰 파일을 OS 자격 증명 저장소로 옮기고 싶을 때.

### O-32 Docker Desktop 업그레이드와 데이터 디스크 교체 (환경 작업) — `해결됨`
- 2026-10-05, SearXNG 를 띄우려 했으나 Docker Desktop 4.22.1 이 시작하지 못했다. 원인: 2023 년에 만들어진 Docker 데이터 디스크(`%LOCALAPPDATA%\Docker\wsl\disk\docker_data.vhdx`)가 손상(invalid vhdx). 조치: `winget` 으로 **4.93.0 으로 업그레이드**, 사용자가 손상된 디스크를 `docker_data.vhdx.corrupt-backup` 으로 이름을 바꿔 새로 생성되게 함(Docker 안의 예전 이미지·컨테이너는 사라짐). 상세: [worklog](worklog.md).
- 필요 없으면 `docker_data.vhdx.corrupt-backup`(약 1.4GB)은 사용자가 지운다.

## B. 이번에 하지 않기로 한 것 (구현하지 않음, 기록만) — `제외`

필요해 보여도 지시서에 따라 구현하지 않았다. 구현 중 "필요해 보인" 지점을 같이 적는다.

### O-06 컨텍스트 한도 처리
- 2026-10-05: 컨텍스트를 `131072` 로 늘림 ([ADR-0018](adr/0018-context-131072.md)). 한도 처리 자체는 여전히 없음.
- 이력은 계속 쌓이고 컨텍스트(`-c`, 2단계에서 8192→**131072**)를 넘으면 llama-server 가 오류를 내거나 앞부분을 잘라낼 수 있다(버전에 따라 다름). 지금은 **서버가 주는 HTTP 오류가 `LLMResponseError`→502 로 올라올 뿐**이다.
- **2단계에서 더 가까워졌다**: 이제 이력에 검색 원문(tool 결과)까지 턴 전체를 저장한다. 검색 한 번이 이력에 약 700~800 토큰을 더한다(실측: 검색 후 프롬프트 762 토큰). 128k 로 늘려 당장은 여유가 있지만, 한도 처리가 없으니 길게 쓰면 결국 필요하다. 어떤 기준으로 자를지(예: tool 결과만 먼저 삭제)는 판단이므로 사람이 정한다.
- 나중에 볼 방식: 오래된 턴 삭제, 요약, 토큰 수 계산. 어떤 기준으로 자를지는 판단이므로 사람이 정한다.

### O-07 동시 요청과 이력
- 두 요청이 동시에 오면 둘 다 같은 이력을 읽고 각자 뒤에 붙여서 순서가 섞일 수 있다. 사용자 1명·CLI 하나 전제라 방치. 필요하면 `asyncio.Lock`.

### O-08 스트리밍(SSE)
- 응답 전체를 기다리므로 긴 답변은 체감이 느리다. 나중에 `/chat` 을 SSE 로 바꿀 예정(ADR-0007). 바뀌는 곳: `LLMClient.chat`(스트림 반환), service, router, cli.

### O-09 영속화(DB) · 인증 · 미들웨어 · 헥사고날/Protocol
- 2026-12-18: **Protocol 은 구현했다** — LLM 구현이 둘(로컬 LLM, ChatGPT 플랜)이 되어 `LLMClient` 를 계약으로 뺐다 ([ADR-0025](adr/0025-llm-provider-neutral-client.md)). 
- 그 밖(DB·인증·미들웨어·헥사고날)은 모두 범위 밖. (툴 콜링은 2단계에서 구현했다: [ADR-0020](adr/0020-react-loop-rules.md).) 서버가 `127.0.0.1` 에만 바인딩(기본)되어 있어 인증이 없어도 같은 PC 밖에서는 접근되지 않는다. 호스트를 `0.0.0.0` 으로 바꾸면 **인증 없이 외부에 열리니** 그 전에 인증을 검토해야 한다. llama-server·SearXNG 에도 같다: 포트를 `0.0.0.0` 으로 열면 인증 없는 서버가 열린다(O-21 은 mirrored 로 해결해서 열지 않았다).

### 2단계에서 하지 않기로 한 것 (구현하지 않음, 기록만) — `제외`

지시서의 "이번에 하지 않는 것". 스트리밍(O-08), 영속화(DB, O-09), 컨텍스트 한도 처리(O-06)는 위 항목에 있다.

### O-33 페이지 본문 가져오기·추출
- 1단계는 검색 결과의 **스니펫만** LLM 에 넘긴다. **필요해 보인 지점**: 스니펫은 사이트가 요약해 둔 짧은 문장이라 숫자(기온·강수확률 등)를 자르거나 오래된 내용일 수 있다. 실제 대화에서 날씨 답이 스니펫에 의존했고, 정확성은 따로 검증하지 않았다.

### O-34 BM25 · 형태소 분석 · reranker
- 하지 않았다. 결과 순서는 SearXNG 가 준 그대로이고 상위 5개를 쓴다(`SEARCH_RESULT_COUNT`). 나중에 본문을 가져오게 되면 관련 문단을 고르는 데 필요해진다.

### O-35 검색어 재작성 단계
- 하지 않았다. 검색어는 LLM 이 툴 인자로 직접 만든다. **관찰**: 모델이 질문에 날짜를 붙여 검색했다(`서울 날씨 2026년 10월 5일`). 이게 결과에 좋은지는 판단하지 않았다.

### O-36 에이전트 프레임워크(LangChain, LangGraph 등)
- 쓰지 않았다. 루프는 `chat/service.py` 한 곳에 직접 구현했다.

### O-37 출처 우선순위 목록
- 하지 않았다. 어떤 사이트를 더 믿을지는 판단이라 사람이 정한다. 답변에 출처 URL 을 항상 붙이는 규칙도 두지 않았다(시스템 프롬프트는 "검색 결과가 있으면 그것을 근거로 답한다"까지).

### O-38 평가 질문 세트
- 만들지 않았다. 검색이 필요한 질문/잡담/후속 질문 각 1개를 CLI 로 확인했을 뿐이고([worklog](worklog.md)), 답의 품질을 자동 평가하지 않는다.

### O-39 툴 호출 텍스트 누출 감지
- 하지 않았다. 서버가 툴 호출 파싱에 실패해서 호출 텍스트가 `content` 에 그대로 나오면 그것이 최종 답으로 돌아간다. 감지 대신 라운드별 `content` 원문을 로그에 남긴다. 이번 실서버 확인에서는 이런 일이 **관찰되지 않았다**(다만 몇 건만 봤다).
