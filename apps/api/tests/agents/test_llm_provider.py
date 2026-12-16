"""Tests for the Claude provider (fake SDK client) and the heuristic fallback path."""

from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import BaseModel

from app.agents.common import structured_or_heuristic
from app.llm.provider import (
    REFUSAL_FALLBACK_BETA,
    AnthropicProvider,
    HeuristicProvider,
    LLMError,
    LLMRefusalError,
)


class Verdict(BaseModel):
    label: str
    confidence: float


class FakeMessages:
    def __init__(self, response: Any) -> None:
        self.response = response
        self.calls: list[dict[str, Any]] = []

    async def parse(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        return self.response


def fake_client(response: Any) -> tuple[Any, FakeMessages]:
    messages = FakeMessages(response)
    return SimpleNamespace(beta=SimpleNamespace(messages=messages)), messages


@pytest.mark.asyncio
async def test_anthropic_provider_sends_structured_request_with_fallbacks() -> None:
    client, messages = fake_client(
        SimpleNamespace(stop_reason="end_turn", parsed_output=Verdict(label="hot", confidence=0.9))
    )
    provider = AnthropicProvider(model="claude-opus-5-5", effort="medium", client=client)

    result = await provider.generate(system="sys", prompt="classify", schema=Verdict, effort="low")

    assert result == Verdict(label="hot", confidence=0.9)
    call = messages.calls[0]
    assert call["model"] == "claude-opus-5-5"
    assert call["output_format"] is Verdict
    assert call["output_config"] == {"effort": "low"}
    assert call["betas"] == [REFUSAL_FALLBACK_BETA]
    assert call["fallbacks"] == "default"
    assert call["system"] == "sys"
    assert call["messages"] == [{"role": "user", "content": "classify"}]


@pytest.mark.asyncio
async def test_anthropic_provider_raises_on_refusal_and_truncation() -> None:
    client, _ = fake_client(SimpleNamespace(stop_reason="refusal", parsed_output=None))
    with pytest.raises(LLMRefusalError):
        await AnthropicProvider(model="m", client=client).generate(
            system="", prompt="", schema=Verdict
        )

    client, _ = fake_client(SimpleNamespace(stop_reason="max_tokens", parsed_output=None))
    with pytest.raises(LLMError):
        await AnthropicProvider(model="m", client=client).generate(
            system="", prompt="", schema=Verdict
        )


class StubLLM:
    name = "stub-model"
    available = True

    def __init__(self, result: Any = None, exc: Exception | None = None) -> None:
        self.result, self.exc = result, exc

    async def generate(self, **kwargs: Any) -> Any:
        if self.exc:
            raise self.exc
        return self.result


class StubCtx:
    def __init__(self, llm: Any) -> None:
        self.llm = llm
        self.logs: list[str] = []

    async def log(self, message: str, **data: Any) -> None:
        self.logs.append(message)


@pytest.mark.asyncio
async def test_structured_or_heuristic_selects_engine() -> None:
    heuristic = lambda: Verdict(label="fallback", confidence=0.1)  # noqa: E731

    result, engine = await structured_or_heuristic(
        StubCtx(HeuristicProvider()),
        system="",
        prompt="",
        schema=Verdict,
        heuristic=heuristic,  # type: ignore[arg-type]
    )
    assert (result.label, engine) == ("fallback", "heuristic")

    model_result = Verdict(label="model", confidence=0.8)
    result, engine = await structured_or_heuristic(
        StubCtx(StubLLM(model_result)),
        system="",
        prompt="",
        schema=Verdict,
        heuristic=heuristic,  # type: ignore[arg-type]
    )
    assert (result.label, engine) == ("model", "stub-model")

    ctx = StubCtx(StubLLM(exc=LLMRefusalError("no")))
    result, engine = await structured_or_heuristic(
        ctx,
        system="",
        prompt="",
        schema=Verdict,
        heuristic=heuristic,  # type: ignore[arg-type]
    )
    assert result.label == "fallback" and engine == "heuristic (model declined)"
    assert ctx.logs


@pytest.mark.asyncio
async def test_invalid_model_output_degrades_but_outage_propagates() -> None:
    from app.llm.provider import LLMUnavailableError

    heuristic = lambda: Verdict(label="fallback", confidence=0.1)  # noqa: E731
    ctx = StubCtx(StubLLM(exc=LLMError("invalid structured output")))
    result, engine = await structured_or_heuristic(
        ctx,
        system="",
        prompt="",
        schema=Verdict,
        heuristic=heuristic,  # type: ignore[arg-type]
    )
    assert result.label == "fallback" and engine == "heuristic (model output invalid)"

    with pytest.raises(LLMUnavailableError):
        await structured_or_heuristic(
            StubCtx(StubLLM(exc=LLMUnavailableError("down"))),  # type: ignore[arg-type]
            system="",
            prompt="",
            schema=Verdict,
            heuristic=heuristic,
        )
