# 작업 규칙

## LLM 공급자 중립

개발 기간에는 ChatGPT 구독 플랜(Responses API)을 로컬 LLM 대신 쓴다. 나중에 로컬 LLM 으로 되돌릴 수 있도록 **GPT 내장 기능을 쓰지 않는다.** (내장 web_search, file_search, code_interpreter 등) 필요한 기능은 직접 구현한다. 예: 웹 검색은 SearXNG + 우리가 정의한 `web_search` function tool.
