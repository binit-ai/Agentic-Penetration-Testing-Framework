import pytest

from pentestdag.agents.agent_node import AgentNode
from pentestdag.core.context import ExecutionContext
from pentestdag.core.node_base import NodeStatus
from pentestdag.core.playbook import NodeSpec
from pentestdag.llm.base import ConversationTurn, LLMClient, LLMResponse, ToolCall, ToolDefinition
from pentestdag.tools import base as tools_base
from pentestdag.tools.base import ToolParams, ToolResult, register_tool


class _AllowAll:
    def is_in_scope(self, host: str) -> bool:
        return True


class ScriptedLLMClient(LLMClient):
    """Returns pre-scripted responses in order; the last one repeats if the
    loop asks for more turns than were scripted."""

    def __init__(self, responses: list[LLMResponse]) -> None:
        self.responses = responses
        self.calls = 0
        self.seen_turns: list[list[ConversationTurn]] = []
        self.seen_systems: list[str] = []

    async def generate(self, *, system, turns, tools, model):
        self.seen_turns.append(list(turns))
        self.seen_systems.append(system)
        response = self.responses[min(self.calls, len(self.responses) - 1)]
        self.calls += 1
        return response


def _spec(**overrides) -> NodeSpec:
    base = dict(id="n1", type="agent", tools=[], max_iterations=5)
    base.update(overrides)
    return NodeSpec(**base)


def _finish_call(summary="done", findings=None, artifacts=None) -> ToolCall:
    return ToolCall(
        id="finish_1",
        name="finish",
        arguments={"summary": summary, "findings": findings or [], "artifacts": artifacts or {}},
    )


@pytest.fixture(autouse=True)
def _clean_tools():
    tools_base._reset_for_tests()
    yield
    tools_base._reset_for_tests()


def _register_echo_tool(fail_times: int = 0):
    calls = {"count": 0}

    class _EchoParams(ToolParams):
        host: str = "example.com"

        def target_host(self):
            return self.host

    async def _echo(context, params: _EchoParams) -> ToolResult:
        calls["count"] += 1
        if calls["count"] <= fail_times:
            return ToolResult(ok=False, error="scripted tool failure")
        return ToolResult(ok=True, output="echoed")

    register_tool("echo", description="echo tool", params_model=_EchoParams)(_echo)
    return calls


@pytest.mark.asyncio
async def test_immediate_finish_produces_completed_result() -> None:
    llm = ScriptedLLMClient([LLMResponse(text="", tool_calls=[_finish_call(summary="all good")])])
    context = ExecutionContext(llm_client=llm, scope=_AllowAll())
    node = AgentNode(_spec())

    result = await node.run(context)

    assert result.status == NodeStatus.COMPLETED
    assert result.summary == "all good"
    assert result.findings == []
    assert result.artifacts == {}


@pytest.mark.asyncio
async def test_target_url_reaches_the_system_prompt() -> None:
    # Regression test: the first active node in a playbook has nothing
    # upstream to infer a target from — context.target_url is the only
    # thing that tells it what URL to actually test.
    llm = ScriptedLLMClient([LLMResponse(text="", tool_calls=[_finish_call()])])
    context = ExecutionContext(llm_client=llm, scope=_AllowAll(), target_url="https://example.com/")
    node = AgentNode(_spec())

    await node.run(context)

    assert "https://example.com/" in llm.seen_systems[0]


@pytest.mark.asyncio
async def test_scope_violation_never_reaches_the_real_tool_function() -> None:
    # PLAN.md's Verification section calls this out explicitly: a
    # scope-checked tool call must be refused before the underlying
    # function ever executes — not just report an error afterward.
    calls = _register_echo_tool()
    llm = ScriptedLLMClient(
        [
            LLMResponse(text="", tool_calls=[ToolCall(id="c1", name="echo", arguments={"host": "example.com"})]),
            LLMResponse(text="", tool_calls=[_finish_call(summary="refused, moved on")]),
        ]
    )
    context = ExecutionContext(llm_client=llm, scope=None)  # no scope configured -> fails closed
    node = AgentNode(_spec(tools=["echo"]))

    result = await node.run(context)

    assert result.status == NodeStatus.COMPLETED
    assert calls["count"] == 0  # the tool function itself never ran
    tool_result_turn = llm.seen_turns[1][-1]
    assert tool_result_turn.tool_results[0].is_error


@pytest.mark.asyncio
async def test_no_target_url_still_produces_a_usable_prompt() -> None:
    llm = ScriptedLLMClient([LLMResponse(text="", tool_calls=[_finish_call()])])
    context = ExecutionContext(llm_client=llm, scope=_AllowAll())  # target_url defaults to None
    node = AgentNode(_spec())

    result = await node.run(context)

    assert result.status == NodeStatus.COMPLETED
    assert "No explicit target URL" in llm.seen_systems[0]


@pytest.mark.asyncio
async def test_no_llm_client_fails_clearly() -> None:
    context = ExecutionContext(llm_client=None)
    node = AgentNode(_spec())
    result = await node.run(context)
    assert result.status == NodeStatus.FAILED
    assert "llm_client" in result.error


@pytest.mark.asyncio
async def test_tool_call_then_finish() -> None:
    _register_echo_tool()
    llm = ScriptedLLMClient(
        [
            LLMResponse(text="", tool_calls=[ToolCall(id="c1", name="echo", arguments={"host": "example.com"})]),
            LLMResponse(text="", tool_calls=[_finish_call(summary="used the tool")]),
        ]
    )
    context = ExecutionContext(llm_client=llm, scope=_AllowAll())
    node = AgentNode(_spec(tools=["echo"]))

    result = await node.run(context)

    assert result.status == NodeStatus.COMPLETED
    # The second call to the LLM should have seen the tool's result fed back.
    second_call_turns = llm.seen_turns[1]
    tool_result_turn = second_call_turns[-1]
    assert tool_result_turn.tool_results[0].content == '"echoed"'


@pytest.mark.asyncio
async def test_disallowed_tool_is_rejected_without_crashing() -> None:
    _register_echo_tool()
    llm = ScriptedLLMClient(
        [
            LLMResponse(text="", tool_calls=[ToolCall(id="c1", name="echo", arguments={"host": "example.com"})]),
            LLMResponse(text="", tool_calls=[_finish_call(summary="gave up on the tool")]),
        ]
    )
    context = ExecutionContext(llm_client=llm, scope=_AllowAll())
    # "echo" is registered as a tool but not allowlisted for this node.
    node = AgentNode(_spec(tools=[]))

    result = await node.run(context)

    assert result.status == NodeStatus.COMPLETED
    tool_result_turn = llm.seen_turns[1][-1]
    assert tool_result_turn.tool_results[0].is_error
    assert "not allowed" in tool_result_turn.tool_results[0].content


@pytest.mark.asyncio
async def test_identical_failed_call_is_intercepted_not_retried() -> None:
    calls = _register_echo_tool(fail_times=99)  # always fails
    llm = ScriptedLLMClient(
        [
            LLMResponse(text="", tool_calls=[ToolCall(id="c1", name="echo", arguments={"host": "example.com"})]),
            LLMResponse(text="", tool_calls=[ToolCall(id="c2", name="echo", arguments={"host": "example.com"})]),
            LLMResponse(text="", tool_calls=[_finish_call(summary="gave up")]),
        ]
    )
    context = ExecutionContext(llm_client=llm, scope=_AllowAll())
    node = AgentNode(_spec(tools=["echo"], max_iterations=5))

    result = await node.run(context)

    assert result.status == NodeStatus.COMPLETED
    # The tool function itself should only have actually run once — the
    # second identical call was intercepted, not re-executed.
    assert calls["count"] == 1
    second_attempt_result = llm.seen_turns[2][-1].tool_results[0]
    assert second_attempt_result.is_error
    assert "already tried" in second_attempt_result.content


@pytest.mark.asyncio
async def test_invalid_finish_payload_gets_corrective_message_then_succeeds() -> None:
    bad_finish = ToolCall(id="f1", name="finish", arguments={})  # missing required 'summary'
    llm = ScriptedLLMClient(
        [
            LLMResponse(text="", tool_calls=[bad_finish]),
            LLMResponse(text="", tool_calls=[_finish_call(summary="fixed it")]),
        ]
    )
    context = ExecutionContext(llm_client=llm, scope=_AllowAll())
    node = AgentNode(_spec())

    result = await node.run(context)

    assert result.status == NodeStatus.COMPLETED
    assert result.summary == "fixed it"
    corrective_turn = llm.seen_turns[1][-1]
    assert corrective_turn.tool_results[0].is_error
    assert "schema" in corrective_turn.tool_results[0].content


@pytest.mark.asyncio
async def test_max_iterations_exceeded_without_finish_fails() -> None:
    llm = ScriptedLLMClient([LLMResponse(text="I am thinking...", tool_calls=[])])
    context = ExecutionContext(llm_client=llm, scope=_AllowAll())
    node = AgentNode(_spec(max_iterations=3))

    result = await node.run(context)

    assert result.status == NodeStatus.FAILED
    assert "max_iterations" in result.error
    assert llm.calls == 3


@pytest.mark.asyncio
async def test_tool_definitions_passed_to_llm_include_finish() -> None:
    _register_echo_tool()
    captured_tools = {}

    class CapturingClient(ScriptedLLMClient):
        async def generate(self, *, system, turns, tools, model):
            captured_tools["tools"] = tools
            return await super().generate(system=system, turns=turns, tools=tools, model=model)

    llm = CapturingClient([LLMResponse(text="", tool_calls=[_finish_call()])])
    context = ExecutionContext(llm_client=llm, scope=_AllowAll())
    node = AgentNode(_spec(tools=["echo"]))

    await node.run(context)

    names = {t.name for t in captured_tools["tools"]}
    assert names == {"echo", "finish"}
    assert all(isinstance(t, ToolDefinition) for t in captured_tools["tools"])


class FakeRunManager:
    """Records append_transcript_turn calls instead of touching the
    filesystem — RunManager's own I/O is tested in test_run_manager.py."""

    def __init__(self) -> None:
        self.turns: list[tuple[str, dict]] = []

    def append_transcript_turn(self, node_id: str, turn: dict) -> None:
        self.turns.append((node_id, turn))


@pytest.mark.asyncio
async def test_every_turn_is_recorded_to_the_transcript_when_run_manager_set() -> None:
    llm = ScriptedLLMClient(
        [
            LLMResponse(text="thinking", tool_calls=[]),
            LLMResponse(text="", tool_calls=[_finish_call(summary="done")]),
        ]
    )
    run_manager = FakeRunManager()
    context = ExecutionContext(llm_client=llm, scope=_AllowAll(), run_manager=run_manager)
    node = AgentNode(_spec(id="n1"))

    await node.run(context)

    node_ids = {node_id for node_id, _ in run_manager.turns}
    assert node_ids == {"n1"}
    # initial user turn + 2 assistant turns + 1 nudge turn = 4
    assert len(run_manager.turns) == 4
    assert run_manager.turns[0][1]["role"] == "user"
    assert run_manager.turns[0][1]["text"] == "Begin this phase."


@pytest.mark.asyncio
async def test_no_run_manager_does_not_crash() -> None:
    llm = ScriptedLLMClient([LLMResponse(text="", tool_calls=[_finish_call()])])
    context = ExecutionContext(llm_client=llm, scope=_AllowAll())  # run_manager defaults to None
    node = AgentNode(_spec())

    result = await node.run(context)

    assert result.status == NodeStatus.COMPLETED
