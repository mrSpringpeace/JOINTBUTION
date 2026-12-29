"""Plain content of one assessment report. Nothing here computes a result.

The report is built from a finished run and its envelope. It carries no date
or user name, so the same project and version always give the same file.
"""

from __future__ import annotations

from dataclasses import dataclass

from jointbution import __version__
from jointbution.core import (
    AssessmentSource,
    AssessmentSummary,
    JointEnvelope,
    LoadCaseDefinition,
    LoadCombinationDefinition,
    ProjectDocument,
)
from jointbution.io import AssessmentIdentity, assessment_identity
from jointbution.orchestration import (
    LoadSetRun,
    LoadSetTemperature,
    assess_load_sets,
    load_set_temperature,
    require_complete_run,
    solve_load_sets,
    with_load_case,
)
from jointbution.reporting.envelope_view import EnvelopeView, envelope_view
from jointbution.reporting.rows import (
    ConnectorForceView,
    JointCheckRow,
    connector_force_views,
    joint_rows,
)


@dataclass(frozen=True, slots=True)
class ReportLoadSet:
    """One case or combination. ``error_code`` explains an absent result."""

    load_set_id: str
    definition: LoadCaseDefinition | LoadCombinationDefinition
    temperature: LoadSetTemperature
    input_hash: str
    error_code: str | None
    forces: tuple[ConnectorForceView, ...]
    rows: tuple[JointCheckRow, ...]
    summary: AssessmentSummary | None


@dataclass(frozen=True, slots=True)
class AssessmentReport:
    document: ProjectDocument
    application_version: str
    identity: AssessmentIdentity
    envelope: EnvelopeView
    load_sets: tuple[ReportLoadSet, ...]
    sources: tuple[AssessmentSource, ...]


def solved_report(document: ProjectDocument) -> AssessmentReport:
    """Run the common pipeline and collect its report."""

    solved = with_load_case(document)
    run = solve_load_sets(solved)
    envelope = None if solved.assessment_input is None else assess_load_sets(solved, run)
    return build_report(document, run, envelope)


def build_report(
    document: ProjectDocument,
    run: LoadSetRun,
    envelope: JointEnvelope | None,
) -> AssessmentReport:
    """Collect the content of ``run``. ``document`` must be its frozen input.

    ``envelope`` is None for a project without an assessed joint. The report
    then holds the force distribution only and says so.
    """

    solved = with_load_case(document)
    require_complete_run(solved, run)
    definitions: dict[str, LoadCaseDefinition | LoadCombinationDefinition] = {
        case.case_id: case for case in solved.load_cases
    }
    definitions.update({item.combination_id: item for item in solved.load_combinations})
    load_sets: list[ReportLoadSet] = []
    sources: dict[tuple[str, str, str], AssessmentSource] = {}
    cases = {} if envelope is None else {item.load_set_id: item for item in envelope.cases}
    for entry in run.entries:
        case = cases.get(entry.load_set_id)
        assessment = None if case is None else case.assessment
        forces: tuple[ConnectorForceView, ...] = ()
        if entry.bundle is not None:
            forces = connector_force_views(entry.bundle)
        if assessment is not None:
            for result in assessment.ordered_results():
                for source in result.check.sources:
                    key = (source.source_id, source.revision, source.locator)
                    sources.setdefault(key, source)
        load_sets.append(
            ReportLoadSet(
                load_set_id=entry.load_set_id,
                definition=definitions[entry.load_set_id],
                temperature=load_set_temperature(solved, entry.load_set_id),
                input_hash="" if entry.bundle is None else entry.bundle.request.input_hash,
                error_code=entry.error_code or (None if case is None else case.error_code),
                forces=forces,
                rows=() if assessment is None else joint_rows(assessment),
                summary=None if assessment is None else assessment.summary,
            )
        )
    return AssessmentReport(
        document=document,
        application_version=__version__,
        identity=assessment_identity(document),
        envelope=envelope_view(envelope, run),
        load_sets=tuple(load_sets),
        sources=tuple(sources[key] for key in sorted(sources)),
    )
