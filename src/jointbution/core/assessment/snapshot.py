"""Embedded allowable snapshots frozen with a project. No matching or inference."""

from __future__ import annotations

from dataclasses import dataclass

from jointbution.core.assessment._validation import (
    require_nonblank,
    require_tuple_of,
    require_unique_ids,
)
from jointbution.core.assessment.allowable import AllowableDefinition
from jointbution.core.errors import InvalidAssessmentError


@dataclass(frozen=True, slots=True)
class EmbeddedAllowableSnapshot:
    """Sourced allowable claims copied into the project. Hash lives in I/O."""

    snapshot_id: str
    library_id: str
    library_revision: str
    allowables: tuple[AllowableDefinition, ...]

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "snapshot_id",
            require_nonblank(
                self.snapshot_id,
                field="snapshot_id",
                code="INVALID_SNAPSHOT_ID",
            ),
        )
        object.__setattr__(
            self,
            "library_id",
            require_nonblank(
                self.library_id,
                field="library_id",
                code="INVALID_LIBRARY_ID",
            ),
        )
        object.__setattr__(
            self,
            "library_revision",
            require_nonblank(
                self.library_revision,
                field="library_revision",
                code="INVALID_LIBRARY_REVISION",
            ),
        )
        allowables = require_tuple_of(
            self.allowables,
            AllowableDefinition,
            field="allowables",
            type_code="INVALID_ALLOWABLES",
        )
        object.__setattr__(self, "allowables", allowables)
        if not allowables:
            raise InvalidAssessmentError(
                "EMPTY_ALLOWABLES",
                "an embedded snapshot must contain at least one allowable.",
            )
        require_unique_ids(
            tuple(item.allowable_id for item in allowables),
            field="allowables",
            duplicate_code="DUPLICATE_ALLOWABLE_ID",
        )
