"""Grounded Question Answering over retrieved knowledge (RAG)."""

import re
from dataclasses import dataclass, field

from pydantic import BaseModel, Field

from app.llm.provider import LLMError, LLMProvider
from app.rag.embeddings import tokenize
from app.rag.store import SearchHit

ANSWER_SYSTEM = (
    "You answer questions for a sales team using only the numbered knowledge passages "
    "provided. Cite the passages you used by number. If the passages do not contain the "
    "answer, set answerable to false and say briefly what is missing. Be concise and "
    "factual; never invent prices, features, or commitments."
)


class GroundedAnswer(BaseModel):
    answer: str = Field(description="Answer in 1-5 sentences, grounded in the passages")
    citations: list[int] = Field(description="1-based numbers of the passages used")
    answerable: bool = Field(description="False if the passages do not contain the answer")


@dataclass
class AnswerResult:
    answer: str
    answerable: bool
    citations: list[SearchHit] = field(default_factory=list)
    engine: str = "heuristic"


def render_passages(hits: list[SearchHit], max_chars: int = 1200) -> str:
    return "\n\n".join(
        f"[{i}] ({h.document_title})\n{h.content[:max_chars]}" for i, h in enumerate(hits, 1)
    )


def _extractive(question: str, hits: list[SearchHit]) -> AnswerResult:
    q_terms = set(tokenize(question))
    candidates: list[tuple[float, int, str]] = []
    for idx, hit in enumerate(hits):
        for sentence in re.split(r"(?<=[.!?])\s+", hit.content):
            terms = set(tokenize(sentence))
            if not terms:
                continue
            overlap = len(q_terms & terms)
            if overlap:
                candidates.append(
                    (overlap / (len(q_terms) or 1) + hit.score, idx, sentence.strip())
                )
    if not candidates:
        return AnswerResult(
            answer="The knowledge base doesn't appear to cover this question.", answerable=False
        )
    candidates.sort(key=lambda c: c[0], reverse=True)
    picked = candidates[:3]
    used = sorted({idx for _, idx, _ in picked})
    return AnswerResult(
        answer=" ".join(sentence for _, _, sentence in picked),
        answerable=True,
        citations=[hits[i] for i in used],
        engine="heuristic (extractive)",
    )


async def answer_question(question: str, hits: list[SearchHit], llm: LLMProvider) -> AnswerResult:
    if not hits:
        return AnswerResult(
            answer="No relevant knowledge was found for this question.", answerable=False
        )
    if not llm.available:
        return _extractive(question, hits)
    try:
        result = await llm.generate(
            system=ANSWER_SYSTEM,
            prompt=f"Knowledge passages:\n\n{render_passages(hits)}\n\nQuestion: {question}",
            schema=GroundedAnswer,
        )
    except LLMError:  # refusal, invalid output or provider outage: answer extractively
        return _extractive(question, hits)
    cited = [hits[n - 1] for n in sorted(set(result.citations)) if 1 <= n <= len(hits)]
    return AnswerResult(
        answer=result.answer,
        answerable=result.answerable,
        citations=cited,
        engine=llm.name,
    )
