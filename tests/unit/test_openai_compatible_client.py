from dataclasses import dataclass, field

import pytest

from pentestdag.llm.base import ConversationTurn, ToolCall, ToolDefinition, ToolResultMessage
from pentestdag.llm.openai_compatible_client import OpenAICompatibleLLMClient


def test_missing_default_api_key_raises(monkeypatch) -> None:
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with pytest.raises(ValueError, match="OPENAI_API_KEY"):
        OpenAICompatibleLLMClient()


def test_missing_custom_api_key_env_raises_with_that_name(monkeypatch) -> None:
    monkeypatch.delenv("XAI_API_KEY", raising=False)
    with pytest.raises(ValueError, match="XAI_API_KEY"):
        OpenAICompatibleLLMClient(api_key_env="XAI_API_KEY")


def test_explicit_api_key_is_used(monkeypatch) -> None:
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    client = OpenAICompatibleLLMClient(api_key="sk-test-not-real")
    assert client is not None


def test_env_var_api_key_is_read(monkeypatch) -> None:
    monkeypatch.setenv("XAI_API_KEY", "grok-test-key")
    client = OpenAICompatibleLLMClient(api_key_env="XAI_API_KEY")
    assert client is not None


def test_custom_base_url_is_used() -> None:
    client = OpenAICompatibleLLMClient(api_key="sk-test", base_url="https://api.x.ai/v1")
    assert str(client._client.base_url).rstrip("/") == "https://api.x.ai/v1"


@dataclass
class _FakeFunction:
    name: str
    arguments: str


@dataclass
class _FakeToolCall:
    id: str
    function: _FakeFunction


@dataclass
class _FakeMessage:
    content: str | None
    tool_calls: list = field(default_factory=list)


@dataclass
class _FakeChoice:
    message: _FakeMessage
    finish_reason: str = "stop"


@dataclass
class _FakeResponse:
    choices: list


@pytest.mark.asyncio
async def test_generate_translates_text_response(monkeypatch) -> None:
    client = OpenAICompatibleLLMClient(api_key="sk-test")
    captured = {}

    async def fake_create(**kwargs):
        captured.update(kwargs)
        return _FakeResponse(choices=[_FakeChoice(message=_FakeMessage(content="hello"))])

    monkeypatch.setattr(client._client.chat.completions, "create", fake_create)

    response = await client.generate(
        system="be helpful",
        turns=[ConversationTurn(role="user", text="hi")],
        tools=[],
        model="grok-4.6",
    )

    assert response.text == "hello"
    assert response.tool_calls == []
    assert response.stop_reason == "stop"
    assert captured["messages"][0] == {"role": "system", "content": "be helpful"}
    assert captured["messages"][1] == {"role": "user", "content": "hi"}
    assert "tools" not in captured  # omitted when empty


@pytest.mark.asyncio
async def test_generate_translates_tool_call_response(monkeypatch) -> None:
    client = OpenAICompatibleLLMClient(api_key="sk-test")

    async def fake_create(**kwargs):
        return _FakeResponse(
            choices=[
                _FakeChoice(
                    message=_FakeMessage(
                        content="calling a tool",
                        tool_calls=[
                            _FakeToolCall(
                                id="call_1",
                                function=_FakeFunction(name="http_request", arguments='{"url": "https://x"}'),
                            )
                        ],
                    ),
                    finish_reason="tool_calls",
                )
            ]
        )

    monkeypatch.setattr(client._client.chat.completions, "create", fake_create)

    response = await client.generate(
        system="s",
        turns=[ConversationTurn(role="user", text="go")],
        tools=[ToolDefinition(name="http_request", description="d", input_schema={"type": "object"})],
        model="grok-4.6",
    )

    assert response.text == "calling a tool"
    assert response.stop_reason == "tool_calls"
    assert response.tool_calls == [ToolCall(id="call_1", name="http_request", arguments={"url": "https://x"})]


@pytest.mark.asyncio
async def test_generate_passes_tool_definitions_in_openai_shape(monkeypatch) -> None:
    client = OpenAICompatibleLLMClient(api_key="sk-test")
    captured = {}

    async def fake_create(**kwargs):
        captured.update(kwargs)
        return _FakeResponse(choices=[_FakeChoice(message=_FakeMessage(content="ok"))])

    monkeypatch.setattr(client._client.chat.completions, "create", fake_create)

    await client.generate(
        system="s",
        turns=[ConversationTurn(role="user", text="go")],
        tools=[ToolDefinition(name="t", description="d", input_schema={"type": "object", "properties": {}})],
        model="grok-4.6",
    )

    assert captured["tools"] == [
        {
            "type": "function",
            "function": {"name": "t", "description": "d", "parameters": {"type": "object", "properties": {}}},
        }
    ]


@pytest.mark.asyncio
async def test_multiple_tool_results_become_separate_tool_messages(monkeypatch) -> None:
    # Structural difference from Anthropic: OpenAI's protocol has no single
    # message carrying several tool_results — each is its own "tool" turn.
    client = OpenAICompatibleLLMClient(api_key="sk-test")
    captured = {}

    async def fake_create(**kwargs):
        captured.update(kwargs)
        return _FakeResponse(choices=[_FakeChoice(message=_FakeMessage(content="ok"))])

    monkeypatch.setattr(client._client.chat.completions, "create", fake_create)

    turns = [
        ConversationTurn(role="user", text="begin"),
        ConversationTurn(
            role="assistant",
            text="calling tools",
            tool_calls=[
                ToolCall(id="c1", name="t1", arguments={"a": 1}),
                ToolCall(id="c2", name="t2", arguments={"b": 2}),
            ],
        ),
        ConversationTurn(
            role="user",
            tool_results=[
                ToolResultMessage(tool_call_id="c1", content="result 1"),
                ToolResultMessage(tool_call_id="c2", content="result 2", is_error=True),
            ],
        ),
    ]
    await client.generate(system="s", turns=turns, tools=[], model="m")

    messages = captured["messages"]
    assert messages[0] == {"role": "system", "content": "s"}
    assert messages[1] == {"role": "user", "content": "begin"}
    assert messages[2] == {
        "role": "assistant",
        "content": "calling tools",
        "tool_calls": [
            {"id": "c1", "type": "function", "function": {"name": "t1", "arguments": '{"a": 1}'}},
            {"id": "c2", "type": "function", "function": {"name": "t2", "arguments": '{"b": 2}'}},
        ],
    }
    assert messages[3] == {"role": "tool", "tool_call_id": "c1", "content": "result 1"}
    assert messages[4] == {"role": "tool", "tool_call_id": "c2", "content": "result 2"}
