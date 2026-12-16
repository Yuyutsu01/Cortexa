"""LLM Provider Abstraction.

Agents ask for *structured* results (a Pydantic model), never free text, so every
model output is validated before it touches the database.

* :class:`AnthropicProvider` calls Claude through the official SDK using structured
  outputs, an explicit effort level, and server-side refusal fallbacks.
* :class:`~app.llm.groq_provider.GroqProvider` runs open models on Groq (JSON Schema
  structured output, validated and retried).
* :class:`HeuristicProvider` has no model behind it. ``available`` is False, which
  tells each agent to use its own deterministic logic instead. This keeps the
  platform fully functional (and testable in CI) without credentials, and the
  task output always records which engine produced it.
"""

import logging
import os
from typing import Protocol, TypeVar

from pydantic import BaseModel

from app.core.config import Settings, get_settings

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)

REFUSAL_FALLBACK_BETA = "server-side-fallback-2026-07-01"


class LLMError(Exception):
    """Base class for model call failures."""


class LLMUnavailableError(LLMError):
    """Transient failure (network, rate limit, overload). The task should be retried."""


class LLMRefusalError(LLMError):
    """The model (and its fallbacks) declined the request. Retrying will not help."""


class LLMProvider(Protocol):
    """Structured-generation interface shared by all providers."""

    @property
    def name(self) -> str: ...

    @property
    def available(self) -> bool: ...

    async def generate(
        self,
        *,
        system: str,
        prompt: str,
        schema: type[T],
        effort: str | None = None,
        max_tokens: int | None = None,
    ) -> T: ...


class HeuristicProvider:
    """Placeholder provider used when no model is configured."""

    name = "heuristic"
    available = False

    async def generate(
        self,
        *,
        system: str,
        prompt: str,
        schema: type[T],
        effort: str | None = None,
        max_tokens: int | None = None,
    ) -> T:
        raise LLMUnavailableError(
            "No language model is configured; agents use their deterministic heuristics"
        )


class AnthropicProvider:
    """Claude via the Anthropic Python SDK (structured outputs)."""

    available = True

    def __init__(
        self,
        model: str,
        effort: str = "medium",
        max_tokens: int = 16000,
        api_key: str | None = None,
        client: object | None = None,
    ) -> None:
        self.model = model
        self.effort = effort
        self.max_tokens = max_tokens
        if client is None:
            import anthropic

            # Zero-arg construction resolves ANTHROPIC_API_KEY, ANTHROPIC_AUTH_TOKEN or an
            # `ant auth login` profile; an explicit key is only passed when configured.
            client = (
                anthropic.AsyncAnthropic(api_key=api_key) if api_key else anthropic.AsyncAnthropic()
            )
        self._client = client

    @property
    def name(self) -> str:
        return self.model

    async def generate(
        self,
        *,
        system: str,
        prompt: str,
        schema: type[T],
        effort: str | None = None,
        max_tokens: int | None = None,
    ) -> T:
        import anthropic

        try:
            response = await self._client.beta.messages.parse(  # type: ignore[attr-defined]
                model=self.model,
                max_tokens=max_tokens or self.max_tokens,
                system=system,
                messages=[{"role": "user", "content": prompt}],
                output_format=schema,
                output_config={"effort": effort or self.effort},
                # Route declined requests to a fallback model chosen by refusal category.
                betas=[REFUSAL_FALLBACK_BETA],
                fallbacks="default",
            )
        except (
            anthropic.RateLimitError,
            anthropic.APIConnectionError,
            anthropic.APITimeoutError,
            anthropic.InternalServerError,
        ) as exc:
            raise LLMUnavailableError(f"Claude temporarily unavailable: {exc}") from exc
        except anthropic.AuthenticationError as exc:
            raise LLMUnavailableError(f"Claude credentials rejected: {exc}") from exc
        except anthropic.APIStatusError as exc:
            if exc.status_code >= 500:
                raise LLMUnavailableError(f"Claude server error {exc.status_code}") from exc
            raise LLMError(f"Claude request rejected ({exc.status_code}): {exc}") from exc

        if response.stop_reason == "refusal":
            raise LLMRefusalError("The model declined this request")
        if response.stop_reason == "max_tokens":
            raise LLMError("Model output was truncated (max_tokens reached)")
        parsed = response.parsed_output
        if parsed is None:
            raise LLMError("Model returned no structured output")
        if not isinstance(parsed, schema):
            parsed = schema.model_validate(parsed)
        return parsed


_provider: LLMProvider | None = None


def _has_anthropic_credentials(api_key: str) -> bool:
    return bool(
        api_key or os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN")
    )


def _has_groq_credentials(api_key: str) -> bool:
    return bool(api_key or os.environ.get("GROQ_API_KEY"))


def resolve_provider_choice(settings: Settings) -> str:
    """Map ``LLM_PROVIDER`` to a concrete provider name.

    ``auto`` prefers Claude when Anthropic credentials exist, then Groq when a Groq key
    exists, and otherwise the offline heuristics.
    """
    choice = settings.LLM_PROVIDER.lower().strip()
    if choice != "auto":
        return choice
    if _has_anthropic_credentials(settings.ANTHROPIC_API_KEY):
        return "anthropic"
    if _has_groq_credentials(settings.GROQ_API_KEY):
        return "groq"
    return "heuristic"


def build_provider(choice: str, settings: Settings) -> LLMProvider:
    if choice == "anthropic":
        return AnthropicProvider(
            model=settings.LLM_MODEL,
            effort=settings.LLM_EFFORT,
            max_tokens=settings.LLM_MAX_TOKENS,
            api_key=settings.ANTHROPIC_API_KEY or None,
        )
    if choice == "groq":
        from app.llm.groq_provider import GroqProvider

        return GroqProvider(
            model=settings.GROQ_MODEL,
            effort=settings.LLM_EFFORT,
            max_tokens=settings.LLM_MAX_TOKENS,
            api_key=settings.GROQ_API_KEY or None,
        )
    if choice != "heuristic":
        logger.warning("Unknown LLM_PROVIDER %r; using heuristics", choice)
    return HeuristicProvider()


def get_llm_provider() -> LLMProvider:
    """Return the process-wide provider selected by ``LLM_PROVIDER``."""
    global _provider
    if _provider is not None:
        return _provider

    settings = get_settings()
    choice = resolve_provider_choice(settings)
    try:
        _provider = build_provider(choice, settings)
    except Exception as exc:  # SDK missing or misconfigured: degrade, don't crash
        logger.warning("%s provider unavailable (%s); using heuristics", choice, exc)
        _provider = HeuristicProvider()
    logger.info("LLM provider: %s (effort=%s)", _provider.name, settings.LLM_EFFORT)
    return _provider


def set_llm_provider(provider: LLMProvider) -> None:
    """Override the provider (tests, scripts)."""
    global _provider
    _provider = provider


def reset_llm_provider() -> None:
    """Forget the cached provider so the next call re-reads settings."""
    global _provider
    _provider = None
