"""Groq Provider.

Runs agents on open models hosted by Groq (default ``openai/gpt-oss-120b``) through
the official ``groq`` SDK.

Structured output: requests use ``response_format`` with a JSON Schema generated from
the agent's Pydantic model. Models that don't support ``json_schema`` are detected
from the API's 400 response and switched to JSON mode with the schema embedded in the
system prompt. Either way the reply is validated with Pydantic, and an invalid reply
gets one corrective retry before :class:`LLMError` is raised.
"""

import json
import logging
from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError

from app.llm.provider import LLMError, LLMRefusalError, LLMUnavailableError

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)

DEFAULT_GROQ_MODEL = "openai/gpt-oss-120b"

# Groq's reasoning models accept low | medium | high.
EFFORT_TO_REASONING = {
    "low": "low",
    "medium": "medium",
    "high": "high",
    "xhigh": "high",
    "max": "high",
}


def _supports_reasoning_effort(model: str) -> bool:
    return "gpt-oss" in model or "qwen3" in model


class GroqProvider:
    """Structured generation on Groq-hosted models."""

    available = True

    def __init__(
        self,
        model: str = DEFAULT_GROQ_MODEL,
        effort: str = "medium",
        max_tokens: int = 8000,
        api_key: str | None = None,
        client: object | None = None,
    ) -> None:
        self.model = model
        self.effort = effort
        self.max_tokens = max_tokens
        self._json_schema_supported = True
        if client is None:
            import groq

            client = groq.AsyncGroq(api_key=api_key) if api_key else groq.AsyncGroq()
        self._client = client

    @property
    def name(self) -> str:
        return f"groq:{self.model}"

    def _response_format(self, schema: type[BaseModel]) -> dict[str, Any]:
        if self._json_schema_supported:
            return {
                "type": "json_schema",
                "json_schema": {"name": schema.__name__, "schema": schema.model_json_schema()},
            }
        return {"type": "json_object"}

    def _system_prompt(self, system: str, schema: type[BaseModel]) -> str:
        if self._json_schema_supported:
            return system
        return (
            f"{system}\n\nRespond with a single JSON object that matches this JSON Schema "
            f"exactly, with no other text:\n{json.dumps(schema.model_json_schema())}"
        )

    async def _complete(
        self, messages: list[dict[str, str]], schema: type[BaseModel], effort: str
    ) -> Any:
        import groq

        kwargs: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "response_format": self._response_format(schema),
            "max_completion_tokens": self.max_tokens,
        }
        if _supports_reasoning_effort(self.model):
            kwargs["reasoning_effort"] = EFFORT_TO_REASONING.get(effort, "medium")
        try:
            return await self._client.chat.completions.create(**kwargs)  # type: ignore[attr-defined]
        except (
            groq.RateLimitError,
            groq.APIConnectionError,
            groq.APITimeoutError,
            groq.InternalServerError,
        ) as exc:
            raise LLMUnavailableError(f"Groq temporarily unavailable: {exc}") from exc
        except groq.AuthenticationError as exc:
            raise LLMUnavailableError(f"Groq credentials rejected: {exc}") from exc
        except groq.BadRequestError as exc:
            text = str(exc).lower()
            if self._json_schema_supported and ("json_schema" in text or "response_format" in text):
                logger.info("Groq model %s lacks json_schema support; using JSON mode", self.model)
                self._json_schema_supported = False
                return None  # caller rebuilds the request in JSON mode
            raise LLMError(f"Groq rejected the request: {exc}") from exc
        except groq.APIStatusError as exc:
            if exc.status_code >= 500:
                raise LLMUnavailableError(f"Groq server error {exc.status_code}") from exc
            raise LLMError(f"Groq request failed ({exc.status_code}): {exc}") from exc

    async def generate(
        self,
        *,
        system: str,
        prompt: str,
        schema: type[T],
        effort: str | None = None,
        max_tokens: int | None = None,
    ) -> T:
        level = effort or self.effort
        user: list[dict[str, str]] = [{"role": "user", "content": prompt}]
        last_error = ""
        for attempt in range(2):
            messages = [{"role": "system", "content": self._system_prompt(system, schema)}, *user]
            response = await self._complete(messages, schema, level)
            if response is None:  # downgraded to JSON mode; retry immediately
                messages = [
                    {"role": "system", "content": self._system_prompt(system, schema)},
                    *user,
                ]
                response = await self._complete(messages, schema, level)
            choice = response.choices[0]
            if choice.finish_reason == "length":
                raise LLMError("Model output was truncated (max tokens reached)")
            if choice.finish_reason == "content_filter":
                raise LLMRefusalError("The model's output was blocked by a content filter")
            content = choice.message.content or ""
            try:
                return schema.model_validate_json(content)
            except ValidationError as exc:
                last_error = str(exc.errors(include_url=False)[:3])
                logger.info(
                    "Groq output failed validation (attempt %d): %s", attempt + 1, last_error
                )
                user = [
                    *user,
                    {"role": "assistant", "content": content},
                    {
                        "role": "user",
                        "content": "That JSON did not match the required schema "
                        f"({last_error}). Reply again with only a corrected JSON object.",
                    },
                ]
        raise LLMError(f"Groq returned invalid structured output: {last_error}")
