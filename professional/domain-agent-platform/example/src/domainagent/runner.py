"""The agent runner: an LLM protocol, a tool loop and session capture."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping, Protocol, Sequence

from domainagent.hidden import HiddenParamProxy
from domainagent.session import SessionRecorder
from domainagent.tools import Decision, ToolPolicy, ToolSchema

MAX_STEPS = 6


@dataclass(frozen=True)
class Message:
    role: str
    content: str


@dataclass(frozen=True)
class ToolCall:
    name: str
    args: Mapping[str, Any]


@dataclass(frozen=True)
class Step:
    text: str | None = None
    call: ToolCall | None = None


class LLM(Protocol):
    def next_step(self, messages: Sequence[Message], tools: Sequence[ToolSchema]) -> Step: ...


@dataclass
class TurnResult:
    text: str
    tools: list[str] = field(default_factory=list)
    denied: list[str] = field(default_factory=list)


class AgentRunner:
    def __init__(
        self,
        llm: LLM,
        proxy: HiddenParamProxy,
        policy: ToolPolicy,
        recorder: SessionRecorder | None = None,
    ) -> None:
        self._llm = llm
        self._proxy = proxy
        self._policy = policy
        self._recorder = recorder or SessionRecorder()
        self._messages: list[Message] = []
        self._turn = 0

    def _shown_tools(self) -> list[ToolSchema]:
        schemas = self._proxy.visible_schemas()
        names = set(self._policy.visible([schema.name for schema in schemas]))
        return [schema for schema in schemas if schema.name in names]

    def _execute(self, call: ToolCall, result: TurnResult) -> str:
        if self._policy.decide(call.name) is Decision.DENY:
            result.denied.append(call.name)
            return f"denied: {call.name} is not available"
        found = self._proxy.problems(call.name, call.args)
        if found:
            return "error: " + "; ".join(found)
        result.tools.append(call.name)
        return self._proxy.call(call.name, call.args)

    def run_turn(self, user_text: str) -> TurnResult:
        turn = self._turn
        self._turn += 1
        self._messages.append(Message("user", user_text))
        self._recorder.append("user", turn, text=user_text)
        result = TurnResult(text="")
        for _ in range(MAX_STEPS):
            step = self._llm.next_step(self._messages, self._shown_tools())
            if step.call is None:
                result.text = step.text or ""
                break
            self._recorder.append("tool_call", turn, name=step.call.name, args=dict(step.call.args))
            output = self._execute(step.call, result)
            self._recorder.append("tool_result", turn, name=step.call.name, text=output)
            self._messages.append(Message("tool", output))
        self._messages.append(Message("assistant", result.text))
        self._recorder.append("assistant", turn, text=result.text)
        return result
