"""Immutable file snapshots captured for an external-change decision."""
from dataclasses import dataclass


@dataclass(frozen=True)
class ReviewDocument:
    path: str
    before: str | None
    after: str | None
