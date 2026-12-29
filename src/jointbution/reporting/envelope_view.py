"""Qt-free projection of the envelope over all load sets.

The panel, the top bar and the report show the same rows. Every number is
copied from ``JointEnvelope``; the smallest copied reserve factor is only
picked out, never computed again.
"""

from __future__ import annotations

from dataclasses import dataclass

from jointbution.core import (
    AssessmentCheckKind,
    AssessmentCompleteness,
    AssessmentVerdict,
    JointEnvelope,
)
from jointbution.orchestration import LoadSetRun

STATE_NONE = "none"
# Forces are solved, but the project states no members and layers to assess.
STATE_NOT_ASSESSED = "not_assessed"
STATE_PASS = "pass"
STATE_FAIL = "fail"
STATE_INCOMPLETE = "incomplete"
STATE_NOT_APPLICABLE = "not_applicable"


@dataclass(frozen=True, slots=True)
class EnvelopeRow:
    """One check over every load set. ``load_set_ids`` explains the state."""

    kind: AssessmentCheckKind
    subject: str
    reserve_factor: float | None
    governing_load_set_id: str | None
    state: str
    load_set_ids: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class EnvelopeView:
    """State shown in the top bar. ``minimum`` is the row with the lowest RF."""

    state: str
    rows: tuple[EnvelopeRow, ...]
    minimum: EnvelopeRow | None
    failed_load_sets: tuple[tuple[str, str], ...]
    tension_assessed: bool


def _row_state(
    failing: tuple[str, ...],
    incomplete: tuple[str, ...],
    not_applicable: tuple[str, ...],
    load_set_count: int,
) -> tuple[str, tuple[str, ...]]:
    if failing:
        return STATE_FAIL, failing
    if incomplete:
        return STATE_INCOMPLETE, incomplete
    if len(not_applicable) == load_set_count:
        return STATE_NOT_APPLICABLE, ()
    return STATE_PASS, ()


def envelope_state(envelope: JointEnvelope) -> str:
    """Traffic light of the joint. A pass needs a complete assessment."""

    if envelope.verdict is AssessmentVerdict.FAIL:
        return STATE_FAIL
    if envelope.completeness is AssessmentCompleteness.INCOMPLETE:
        return STATE_INCOMPLETE
    if envelope.verdict is AssessmentVerdict.PASS:
        return STATE_PASS
    if envelope.verdict is AssessmentVerdict.NOT_APPLICABLE:
        return STATE_NOT_APPLICABLE
    return STATE_INCOMPLETE


def envelope_view(envelope: JointEnvelope | None, run: LoadSetRun | None) -> EnvelopeView:
    """Project the envelope. Without one, ``run`` tells solved forces from no result."""

    if envelope is None:
        solved = run is not None and any(entry.bundle is not None for entry in run.entries)
        return EnvelopeView(STATE_NOT_ASSESSED if solved else STATE_NONE, (), None, (), False)
    rows: list[EnvelopeRow] = []
    minimum: EnvelopeRow | None = None
    for item in envelope.rows:
        state, load_set_ids = _row_state(
            item.failing_load_set_ids,
            item.incomplete_load_set_ids,
            item.not_applicable_load_set_ids,
            len(envelope.cases),
        )
        if not item.required:
            # The author switched this check off. It is neither open work nor a pass.
            state, load_set_ids = STATE_NOT_ASSESSED, ()
        row = EnvelopeRow(
            item.kind,
            item.subject_id,
            item.min_reserve_factor,
            item.governing_load_set_id,
            state,
            load_set_ids,
        )
        rows.append(row)
        if row.reserve_factor is not None and (
            minimum is None
            or minimum.reserve_factor is None
            or row.reserve_factor < minimum.reserve_factor
        ):
            minimum = row
    return EnvelopeView(
        state=envelope_state(envelope),
        rows=tuple(rows),
        minimum=minimum,
        failed_load_sets=tuple(
            (case.load_set_id, case.error_code)
            for case in envelope.cases
            if case.error_code is not None
        ),
        tension_assessed=any(
            case.assessment is not None and case.assessment.tension_assessed
            for case in envelope.cases
        ),
    )
