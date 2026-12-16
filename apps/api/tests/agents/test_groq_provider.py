"""Groq provider (fake SDK client) and provider selection."""

from types import SimpleNamespace
from typing import Any

import groq
import httpx
import pytest
from pydantic import BaseModel

from app.core.config import Settings
from app.llm.groq_provider import GroqProvider
from app.llm.provider import LLMError, LLMRefusalError, LLMUnavailableError, resolve_provider_choice


class Verdict(BaseModel):
    label: str
    confidence: float


def reply(content: str, finish_reason: str = "stop") -> Any:
    return SimpleNamespace(
        choices=[
            SimpleNamespace(finish_reason=finish_reason, message=SimpleNamespace(content=content))
        ]
    )


class FakeCompletions:
    def __init__(self, *outcomes: Any) -> None:
        self.outcomes = list(outcomes)
        self.calls: list[dict[str, Any]] = []

    async def create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def provider(
    *outcomes: Any, model: str = "openai/gpt-oss-120b"
) -> tuple[GroqProvider, FakeCompletions]:
    completions = FakeCompletions(*outcomes)
    client = SimpleNamespace(chat=SimpleNamespace(completions=completions))
    return GroqProvider(model=model, effort="medium", client=client), completions


def status_error(cls: type[groq.APIStatusError], code: int, message: str) -> groq.APIStatusError:
    response = httpx.Response(
        code, request=httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
    )
    return cls(message, response=response, body=None)


@pytest.mark.asyncio
async def test_requests_json_schema_and_validates() -> None:
    p, completions = provider(reply('{"label": "hot", "confidence": 0.9}'))

    result = await p.generate(system="sys", prompt="classify", schema=Verdict, effort="xhigh")

    assert result == Verdict(label="hot", confidence=0.9)
    call = completions.calls[0]
    assert call["model"] == "openai/gpt-oss-120b"
    assert call["response_format"]["type"] == "json_schema"
    assert call["response_format"]["json_schema"]["name"] == "Verdict"
    assert call["response_format"]["json_schema"]["schema"]["required"] == ["label", "confidence"]
    assert call["reasoning_effort"] == "high"
    assert call["messages"][0] == {"role": "system", "content": "sys"}
    assert p.name == "groq:openai/gpt-oss-120b"


@pytest.mark.asyncio
async def test_falls_back_to_json_mode_when_schema_unsupported() -> None:
    p, completions = provider(
        status_error(
            groq.BadRequestError, 400, "response_format json_schema is not supported by this model"
        ),
        reply('{"label": "warm", "confidence": 0.5}'),
        model="llama-3.3-70b-versatile",
    )

    result = await p.generate(system="sys", prompt="classify", schema=Verdict)

    assert result.label == "warm"
    retry = completions.calls[1]
    assert retry["response_format"] == {"type": "json_object"}
    assert "JSON Schema" in retry["messages"][0]["content"]
    assert "reasoning_effort" not in retry  # not a reasoning model


@pytest.mark.asyncio
async def test_invalid_output_gets_one_corrective_retry() -> None:
    p, completions = provider(reply('{"label": "hot"}'), reply('{"label": "hot", "confidence": 1}'))

    result = await p.generate(system="", prompt="x", schema=Verdict)

    assert result.confidence == 1
    assert completions.calls[1]["messages"][-1]["role"] == "user"
    assert "did not match" in completions.calls[1]["messages"][-1]["content"]


@pytest.mark.asyncio
async def test_persistently_invalid_output_raises() -> None:
    p, _ = provider(reply("not json"), reply("still not json"))
    with pytest.raises(LLMError):
        await p.generate(system="", prompt="x", schema=Verdict)


@pytest.mark.asyncio
async def test_error_mapping() -> None:
    p, _ = provider(status_error(groq.RateLimitError, 429, "slow down"))
    with pytest.raises(LLMUnavailableError):
        await p.generate(system="", prompt="x", schema=Verdict)

    p, _ = provider(reply("", finish_reason="content_filter"))
    with pytest.raises(LLMRefusalError):
        await p.generate(system="", prompt="x", schema=Verdict)

    p, _ = provider(reply('{"label": "h', finish_reason="length"))
    with pytest.raises(LLMError, match="truncated"):
        await p.generate(system="", prompt="x", schema=Verdict)


def test_auto_selection_prefers_claude_then_groq(monkeypatch: pytest.MonkeyPatch) -> None:
    for var in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "GROQ_API_KEY"):
        monkeypatch.delenv(var, raising=False)

    def choice(**kw: Any) -> str:
        return resolve_provider_choice(Settings(LLM_PROVIDER="auto", **kw))

    assert choice() == "heuristic"
    assert choice(GROQ_API_KEY="gsk_test") == "groq"
    assert choice(GROQ_API_KEY="gsk_test", ANTHROPIC_API_KEY="sk-ant-test") == "anthropic"
    assert resolve_provider_choice(Settings(LLM_PROVIDER="groq")) == "groq"
