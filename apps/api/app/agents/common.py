"""Helpers shared by agents."""

import json
import re
from collections.abc import Callable
from typing import Any, TypeVar

from pydantic import BaseModel

from app.agents.base import AgentContext
from app.llm.provider import LLMError, LLMRefusalError, LLMUnavailableError

T = TypeVar("T", bound=BaseModel)

FREE_EMAIL_DOMAINS = frozenset(
    [
        "gmail.com",
        "googlemail.com",
        "yahoo.com",
        "outlook.com",
        "hotmail.com",
        "live.com",
        "icloud.com",
        "me.com",
        "aol.com",
        "proton.me",
        "protonmail.com",
        "gmx.com",
        "mail.com",
        "yandex.com",
        "zoho.com",
    ]
)


async def structured_or_heuristic(
    ctx: AgentContext,
    *,
    system: str,
    prompt: str,
    schema: type[T],
    heuristic: Callable[[], T],
    effort: str | None = None,
) -> tuple[T, str]:
    """Ask the model for a structured result, or compute it deterministically.

    Returns ``(result, engine)``. Transient model failures propagate (the runtime
    retries the task). A refusal, or output that still fails validation after the
    provider's own retry, degrades to the heuristic and is logged.
    """
    if not ctx.llm.available:
        return heuristic(), "heuristic"
    try:
        result = await ctx.llm.generate(system=system, prompt=prompt, schema=schema, effort=effort)
        return result, ctx.llm.name
    except LLMRefusalError:
        await ctx.log("Model declined; used deterministic heuristic instead")
        return heuristic(), "heuristic (model declined)"
    except LLMUnavailableError:
        raise
    except LLMError as exc:
        await ctx.log(f"Model output unusable ({exc}); used deterministic heuristic instead")
        return heuristic(), "heuristic (model output invalid)"


def as_json(data: Any) -> str:
    return json.dumps(data, indent=2, default=str, sort_keys=True)


def email_domain(email: str | None) -> str | None:
    if not email or "@" not in email:
        return None
    return email.rsplit("@", 1)[1].lower().strip()


def website_domain(url: str | None) -> str | None:
    if not url:
        return None
    host = re.sub(r"^[a-z]+://", "", url.strip().lower()).split("/")[0].split(":")[0]
    return host.removeprefix("www.") or None


def company_from_domain(domain: str | None) -> str | None:
    if not domain or domain in FREE_EMAIL_DOMAINS:
        return None
    label = domain.split(".")[0]
    return " ".join(part.capitalize() for part in re.split(r"[-_]", label) if part) or None


def first_name(full_name: str) -> str:
    return (full_name.strip().split() or ["there"])[0]


def keyword_hits(text: str, keywords: dict[str, str]) -> list[str]:
    """Return the labels of keywords present in ``text`` (word-boundary match)."""
    lowered = text.lower()
    return [
        label
        for keyword, label in keywords.items()
        if re.search(rf"(?<![a-z]){re.escape(keyword)}(?![a-z])", lowered)
    ]
