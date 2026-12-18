"""대화 메시지·툴 정의 내부 형식 (공용).

llm(서버 통신)과 chat(대화 이력·툴 루프)이 함께 쓰는 형식이라 어느 한쪽 패키지에 두지 않고 src 바로 아래에 둔다.
HTTP·서버 JSON 형식과 LLM 공급자를 모른다. 공급자 형식으로의 변환은 llm 패키지의 각 구현이 맡는다.
"""
from dataclasses import dataclass
from typing import Any, Literal


@dataclass(frozen=True)
class ToolSpec:
    """LLM 에 제공하는 툴 하나의 정의. 공급자마다 감싸는 JSON 모양이 달라서 내용만 담는다."""

    name: str
    description: str  # LLM 이 툴을 부를지 말지 정하는 근거
    parameters: dict[str, Any]  # 인자 형식 (JSON Schema)


@dataclass(frozen=True)
class ToolCall:
    """LLM 이 요청한 툴 호출 한 건."""

    id: str  # 서버가 붙인 호출 식별자. 결과 메시지(role="tool")의 tool_call_id 와 짝을 이룬다.
    name: str
    arguments: str  # 서버가 준 JSON 문자열 원문. 파싱·검증은 이 형식을 쓰는 쪽(chat)의 일이다.


@dataclass(frozen=True)
class Message:
    """대화 한 줄. 서비스 레이어가 쓰는 내부 형식이며 HTTP 형식은 모른다."""

    role: Literal["system", "user", "assistant", "tool"]
    content: str
    # role="assistant" 일 때만: 이 답에 포함된 툴 호출. 있으면 content 는 비어 있을 수 있다.
    tool_calls: tuple[ToolCall, ...] = ()
    # role="tool" 일 때만: 이 결과가 어느 ToolCall.id 에 대한 것인지.
    tool_call_id: str | None = None
