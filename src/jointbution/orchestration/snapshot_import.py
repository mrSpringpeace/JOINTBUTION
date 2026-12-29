"""Import rule for one embedded library snapshot.

Duplicate ``library_id`` is refused here and is not a ``ProjectDocument``
invariant. A document that already contains two revisions of one library
stays loadable; a new import of that library id does not.
"""

from __future__ import annotations

from dataclasses import replace

from jointbution.core.assessment import EmbeddedAllowableSnapshot
from jointbution.core.errors import InvalidAssessmentError
from jointbution.core.project import ProjectDocument


def embed_allowable_snapshot(
    document: ProjectDocument,
    snapshot: EmbeddedAllowableSnapshot,
) -> ProjectDocument:
    """Append one snapshot and increment ``input_revision`` by one.

    The input document is not mutated. Snapshot-id and allowable-id
    collisions are rejected by ``ProjectDocument`` validation.
    """

    if not isinstance(document, ProjectDocument):
        raise InvalidAssessmentError(
            "INVALID_PROJECT_DOCUMENT",
            "document must be a ProjectDocument.",
        )
    if not isinstance(snapshot, EmbeddedAllowableSnapshot):
        raise InvalidAssessmentError(
            "INVALID_EMBEDDED_SNAPSHOT",
            "snapshot must be an EmbeddedAllowableSnapshot.",
        )
    for existing in document.embedded_library_snapshots:
        if existing.library_id == snapshot.library_id:
            raise InvalidAssessmentError(
                "DUPLICATE_LIBRARY_ID",
                f"library_id {snapshot.library_id!r} is already embedded; "
                "another revision of the same library is not imported.",
            )
    return replace(
        document,
        embedded_library_snapshots=(*document.embedded_library_snapshots, snapshot),
        input_revision=document.input_revision + 1,
    )
