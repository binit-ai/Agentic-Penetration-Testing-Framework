from dataclasses import dataclass

import pytest

from pentestdag.llm.anthropic_client import AnthropicLLMClient
from pentestdag.llm.base import ConversationTurn, ToolCall, ToolDefinition, ToolResultMessage


def test_missing_api_key_raises(monkeypatch) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with pytest.raises(ValueError, match="ANTHROPIC_API_KEY"):
        AnthropicLLMClient()


def test_explicit_api_key_is_used(monkeypatch) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    client = AnthropicLLMClient(api_key="sk-test-not-real")
    assert client is not None


@dataclass
class _FakeBlock:
    type: str
    text: str = ""
    id: str = ""
    name: str = ""
    input: dict | None = None


@dataclass
class _FakeAnthropicResponse:
    content: list
    stop_reason: str = "end_turn"


@pytest.mark.asyncio
async def test_generate_translates_text_response(monkeypatch) -> None:
    client = AnthropicLLMClient(api_key="sk-test-not-real")

    captured = {}

    async def fake_create(**kwargs):
        captured.update(kwargs)
        return _FakeAnthropicResponse(content=[_FakeBlock(type="text", text="hello")])

    monkeypatch.setattr(client._client.messages, "create", fake_create)

    response = await client.generate(
        system="be helpful",
        turns=[ConversationTurn(role="user", text="hi")],
        tools=[],
        model="claude-sonnet-4-5",
    )

    assert response.text == "hello"
    assert response.tool_calls == []
    assert captured["system"] == "be helpful"
    assert captured["messages"] == [{"role": "user", "content": "hi"}]
    assert "tools" not in captured  # omitted when empty, not sent as []


@pytest.mark.asyncio
async def test_generate_translates_tool_use_response(monkeypatch) -> None:
    client = AnthropicLLMClient(api_key="sk-test-not-real")

    async def fake_create(**kwargs):
        return _FakeAnthropicResponse(
            content=[
                _FakeBlock(type="text", text="calling a tool"),
                _FakeBlock(type="tool_use", id="call_1", name="http_request", input={"url": "https://x"}),
            ],
            stop_reason="tool_use",
        )

    monkeypatch.setattr(client._client.messages, "create", fake_create)

    response = await client.generate(
        system="s",
        turns=[ConversationTurn(role="user", text="go")],
        tools=[ToolDefinition(name="http_request", description="d", input_schema={"type": "object"})],
        model="claude-sonnet-4-5",
    )

    assert response.text == "calling a tool"
    assert response.stop_reason == "tool_use"
    assert len(response.tool_calls) == 1
    assert response.tool_calls[0] == ToolCall(id="call_1", name="http_request", arguments={"url": "https://x"})


@pytest.mark.asyncio
async def test_generate_serializes_assistant_and_tool_result_turns(monkeypatch) -> None:
    client = AnthropicLLMClient(api_key="sk-test-not-real")
    captured = {}

    async def fake_create(**kwargs):
        captured.update(kwargs)
        return _FakeAnthropicResponse(content=[_FakeBlock(type="text", text="ok")])

    monkeypatch.setattr(client._client.messages, "create", fake_create)

    turns = [
        ConversationTurn(role="user", text="begin"),
        ConversationTurn(
            role="assistant",
            text="calling tool",
            tool_calls=[ToolCall(id="call_1", name="t", arguments={"a": 1})],
        ),
        ConversationTurn(
            role="user",
            tool_results=[ToolResultMessage(tool_call_id="call_1", content="result text", is_error=False)],
        ),
    ]
    await client.generate(system="s", turns=turns, tools=[], model="m")

    messages = captured["messages"]
    assert messages[0] == {"role": "user", "content": "begin"}
    assert messages[1] == {
        "role": "assistant",
        "content": [
            {"type": "text", "text": "calling tool"},
            {"type": "tool_use", "id": "call_1", "name": "t", "input": {"a": 1}},
        ],
    }
    assert messages[2] == {
        "role": "user",
        "content": [
            {"type": "tool_result", "tool_use_id": "call_1", "content": "result text", "is_error": False}
        ],
    }
