"""Only the fields shown in the signed-in user's learning profile."""

from dataclasses import dataclass


@dataclass(frozen=True)
class LearningProfile:
    display_name: str | None = None
    department: str | None = None
    grade: int | None = None
