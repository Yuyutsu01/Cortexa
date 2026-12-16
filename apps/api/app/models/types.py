"""Shared column types for domain models."""

from enum import StrEnum
from typing import Any

from sqlalchemy import JSON
from sqlalchemy import Enum as SQLEnum
from sqlalchemy.engine import Dialect
from sqlalchemy.types import TypeDecorator, TypeEngine


def enum_column(enum_cls: type[StrEnum], name: str) -> SQLEnum:
    """A portable enum column storing the enum *value* in a VARCHAR.

    Non-native enums avoid PostgreSQL ``ALTER TYPE`` migrations when a new state
    is added, and keep values human-readable in the database.
    """
    return SQLEnum(
        enum_cls,
        name=name,
        native_enum=False,
        length=32,
        validate_strings=True,
        values_callable=lambda members: [m.value for m in members],
    )


class EmbeddingVector(TypeDecorator[list[float]]):
    """Embedding column: ``pgvector`` on PostgreSQL, JSON elsewhere (SQLite tests/dev).

    On PostgreSQL similarity search runs in the database with an HNSW index; other
    dialects fall back to exact cosine similarity computed in Python.
    """

    impl = JSON
    cache_ok = True

    def __init__(self, dim: int) -> None:
        super().__init__()
        self.dim = dim

    def load_dialect_impl(self, dialect: Dialect) -> TypeEngine[Any]:
        if dialect.name == "postgresql":
            from pgvector.sqlalchemy import Vector

            return dialect.type_descriptor(Vector(self.dim))
        return dialect.type_descriptor(JSON())

    def process_bind_param(self, value: list[float] | None, dialect: Dialect) -> Any:
        if value is None:
            return None
        if len(value) != self.dim:
            raise ValueError(f"Embedding has {len(value)} dimensions, expected {self.dim}")
        return [float(x) for x in value]

    def process_result_value(self, value: Any, dialect: Dialect) -> list[float] | None:
        if value is None:
            return None
        # pgvector returns a numpy array; JSON returns a list.
        return [float(x) for x in value]
