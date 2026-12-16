from __future__ import annotations

from dataclasses import dataclass, field
from typing import Generic, TypeVar

T = TypeVar("T")


@dataclass(frozen=True)
class AppResult(Generic[T]):
    """Outcome of a core service call: success/failure, messages and validation errors."""

    success: bool
    value: T | None = None
    messages: list[str] = field(default_factory=list)
    validation_errors: list[str] = field(default_factory=list)

    @classmethod
    def ok(cls, value: T, messages: list[str] | None = None) -> "AppResult[T]":
        return cls(True, value, messages or [])

    @classmethod
    def fail(
        cls,
        message: str,
        validation_errors: list[str] | None = None,
        value: T | None = None,
    ) -> "AppResult[T]":
        return cls(False, value, [message], validation_errors or [])
