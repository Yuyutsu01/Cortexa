"""Document Chunking.

Splits text into overlapping, sentence-aligned passages sized for retrieval: big
enough to carry a complete thought, small enough that a handful fit in a prompt.
"""

import re
from dataclasses import dataclass

SENTENCE_RE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(\[])")


@dataclass(frozen=True)
class Chunk:
    position: int
    content: str

    @property
    def token_estimate(self) -> int:
        return estimate_tokens(self.content)


def estimate_tokens(text: str) -> int:
    """Rough token count (~4 characters per token for English prose)."""
    return max(1, len(text) // 4)


def _sentences(paragraph: str) -> list[str]:
    parts = SENTENCE_RE.split(paragraph.strip())
    return [p.strip() for p in parts if p.strip()]


def _hard_split(text: str, size: int) -> list[str]:
    words, pieces, current = text.split(), [], ""
    for word in words:
        if current and len(current) + len(word) + 1 > size:
            pieces.append(current)
            current = word
        else:
            current = f"{current} {word}".strip()
    if current:
        pieces.append(current)
    return pieces


def chunk_text(text: str, max_chars: int = 900, overlap_chars: int = 150) -> list[Chunk]:
    """Pack sentences into chunks of at most ``max_chars``, carrying a tail overlap."""
    if max_chars <= overlap_chars:
        raise ValueError("max_chars must exceed overlap_chars")
    normalised = text.replace("\r\n", "\n").strip()
    if not normalised:
        return []

    units: list[str] = []
    for paragraph in re.split(r"\n\s*\n", normalised):
        for sentence in _sentences(" ".join(paragraph.split())):
            units.extend(
                _hard_split(sentence, max_chars) if len(sentence) > max_chars else [sentence]
            )

    chunks: list[str] = []
    current: list[str] = []
    length = 0
    for unit in units:
        if current and length + len(unit) + 1 > max_chars:
            chunks.append(" ".join(current))
            # Start the next chunk with the trailing sentences that fit in the overlap.
            tail: list[str] = []
            tail_len = 0
            for sentence in reversed(current):
                if tail_len + len(sentence) + 1 > overlap_chars:
                    break
                tail.insert(0, sentence)
                tail_len += len(sentence) + 1
            current, length = tail, tail_len
        current.append(unit)
        length += len(unit) + 1
    if current:
        chunks.append(" ".join(current))
    return [Chunk(position=i, content=c) for i, c in enumerate(chunks)]
