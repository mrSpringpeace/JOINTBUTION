"""Immutable identity of a cited assessment source."""

from __future__ import annotations

from dataclasses import dataclass

from jointbution.core.assessment._validation import (
    require_https_url,
    require_nonblank,
    require_unique_strings,
)


@dataclass(frozen=True, slots=True)
class AssessmentSource:
    """Document identity for a check or allowable. Not an allowable table.

    ``public_url`` may be None for a controlled non-public snapshot. That
    absence does not relax title, revision, locator or scope. A landing page
    is traceability, not authorization to invent numerical values.
    """

    source_id: str
    title: str
    revision: str
    locator: str
    public_url: str | None
    scope: str
    limitations: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "source_id",
            require_nonblank(self.source_id, field="source_id", code="INVALID_SOURCE_ID"),
        )
        object.__setattr__(
            self,
            "title",
            require_nonblank(self.title, field="title", code="INVALID_TITLE"),
        )
        object.__setattr__(
            self,
            "revision",
            require_nonblank(self.revision, field="revision", code="INVALID_REVISION"),
        )
        object.__setattr__(
            self,
            "locator",
            require_nonblank(self.locator, field="locator", code="INVALID_LOCATOR"),
        )
        object.__setattr__(
            self,
            "public_url",
            require_https_url(self.public_url, field="public_url"),
        )
        object.__setattr__(
            self,
            "scope",
            require_nonblank(self.scope, field="scope", code="INVALID_SCOPE"),
        )
        object.__setattr__(
            self,
            "limitations",
            require_unique_strings(
                self.limitations,
                field="limitations",
                type_code="INVALID_LIMITATIONS",
                duplicate_code="DUPLICATE_LIMITATION",
            ),
        )
