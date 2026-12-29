"""Solve and assess each authored load set without mixing their forces.

``document_for_load_set`` is exact superposition only because R0 and R1 are
linear in the applied forces and free moments when fastener stiffness and
geometry stay fixed. A future non-linear method (contact, preload, clearance,
slip or plastic history) must not reuse this derivation. Positions of the
authored loads are not scaled: the point of application is geometry, and
only ``fx``, ``fy`` and ``mz`` are multiplied by the combination factor.

An explicit load set with no forces and no free moments is ``EMPTY_LOAD_SET``.
That is not a solved zero-demand case. A document with no load cases is left
to the legacy single-set path; this module returns an empty run for it.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from typing import Literal

from jointbution.core.assessment.enums import NetSectionTensionSource
from jointbution.core.assessment.envelope import (
    EnvelopeCaseResult,
    JointEnvelope,
    build_envelope,
)
from jointbution.core.assessment.topology import NetSectionDefinition
from jointbution.core.definition.rigid_planar import FreeMomentDefinition, PlanarForceDefinition
from jointbution.core.enums import Provenance
from jointbution.core.errors import DomainError, InvalidProjectError
from jointbution.core.loads.axial import (
    AxialLoadTerm,
    FastenerAxialLoad,
    FastenerPosition,
    distribute_axial_loads,
)
from jointbution.core.loads.cases import LoadCaseDefinition, LoadCombinationDefinition
from jointbution.core.project import ProjectDocument
from jointbution.core.quantities import Quantity
from jointbution.orchestration.dispatch import FrozenResultBundle, solve_bundle
from jointbution.orchestration.errors import ResultIdentityError
from jointbution.orchestration.joint_assessment import assess_joint_bundle

LoadSetKind = Literal["case", "combination"]
TemperatureOrigin = Literal[
    "own", "own_differs_from_cases", "member_cases", "project", "conflict"
]

# Absorbs the rounding of a Celsius or Fahrenheit entry against kelvin.
_SAME_TEMPERATURE_REL_TOL = 1.0e-9


def _require_load_set_id(value: object) -> str:
    if not isinstance(value, str) or value.strip() == "" or value != value.strip():
        raise InvalidProjectError(
            "INVALID_ID",
            "load_set_id must be a non-empty string without edge whitespace.",
        )
    return value


@dataclass(frozen=True, slots=True)
class LoadSetEntry:
    """One load set's bundle, or the domain error that stopped that set."""

    load_set_id: str
    kind: LoadSetKind
    bundle: FrozenResultBundle | None
    error_code: str | None
    error_message: str | None

    def __post_init__(self) -> None:
        object.__setattr__(self, "load_set_id", _require_load_set_id(self.load_set_id))
        if self.kind not in {"case", "combination"}:
            raise InvalidProjectError(
                "INVALID_LOAD_SET_KIND",
                "kind must be 'case' or 'combination'.",
            )
        failed = self.bundle is None
        if failed:
            if (
                not isinstance(self.error_code, str)
                or self.error_code.strip() == ""
                or not isinstance(self.error_message, str)
                or self.error_message.strip() == ""
            ):
                raise InvalidProjectError(
                    "INVALID_LOAD_SET_ENTRY",
                    "a failed load set records a non-empty error_code and error_message.",
                )
            return
        if self.error_code is not None or self.error_message is not None:
            raise InvalidProjectError(
                "INVALID_LOAD_SET_ENTRY",
                "a solved load set must not carry an error_code or error_message.",
            )


@dataclass(frozen=True, slots=True)
class LoadSetRun:
    """Bundles of one frozen document. A failed set does not drop the others."""

    document: ProjectDocument
    entries: tuple[LoadSetEntry, ...]

    def __post_init__(self) -> None:
        if not isinstance(self.document, ProjectDocument):
            raise InvalidProjectError(
                "INVALID_DOCUMENT",
                "document must be the ProjectDocument that was solved.",
            )
        if not isinstance(self.entries, tuple) or not all(
            isinstance(item, LoadSetEntry) for item in self.entries
        ):
            raise InvalidProjectError(
                "INVALID_COLLECTION",
                "entries must be a tuple of LoadSetEntry.",
            )
        identifiers = [item.load_set_id for item in self.entries]
        if len(identifiers) != len(set(identifiers)):
            raise InvalidProjectError(
                "DUPLICATE_LOAD_SET_ID",
                "A load-set run must not repeat a load set id.",
            )


DEFAULT_CASE_ID = "LC1"


def with_load_case(document: ProjectDocument) -> ProjectDocument:
    """Give a document without cases one case that holds its loads.

    Every run then goes through the same load-set path. The request hash is
    unchanged, because it covers the loads and not the container.
    """

    if document.load_cases:
        return document
    loads = document.analysis_input
    return replace(
        document,
        analysis_input=replace(loads, forces=(), free_moments=()),
        load_cases=(
            LoadCaseDefinition(
                DEFAULT_CASE_ID, "", forces=loads.forces, free_moments=loads.free_moments
            ),
        ),
    )


def load_set_ids(document: ProjectDocument) -> tuple[str, ...]:
    """Cases in authored order, then combinations. Empty when the document has no cases."""

    if not document.load_cases:
        return ()
    return tuple(case.case_id for case in document.load_cases) + tuple(
        item.combination_id for item in document.load_combinations
    )


def _scale_quantity(
    quantity: Quantity,
    factor: float,
    *,
    combination_id: str,
    case_id: str,
) -> Quantity:
    factor_text = format(factor, ".15g")
    return Quantity(
        value=quantity.value * factor,
        unit=quantity.unit,
        provenance=Provenance.DERIVED,
        confidence=quantity.confidence,
        source=(
            f"combination {combination_id} factor {factor_text} of case {case_id}"
        ),
        warnings=quantity.warnings,
    )


def _scale_force(
    force: PlanarForceDefinition,
    factor: float,
    *,
    combination_id: str,
    case_id: str,
) -> PlanarForceDefinition:
    return PlanarForceDefinition(
        load_id=f"{case_id}/{force.load_id}",
        fx=_scale_quantity(
            force.fx,
            factor,
            combination_id=combination_id,
            case_id=case_id,
        ),
        fy=_scale_quantity(
            force.fy,
            factor,
            combination_id=combination_id,
            case_id=case_id,
        ),
        x=force.x,
        y=force.y,
    )


def _scale_moment(
    moment: FreeMomentDefinition,
    factor: float,
    *,
    combination_id: str,
    case_id: str,
) -> FreeMomentDefinition:
    return FreeMomentDefinition(
        load_id=f"{case_id}/{moment.load_id}",
        mz=_scale_quantity(
            moment.mz,
            factor,
            combination_id=combination_id,
            case_id=case_id,
        ),
    )


def _forces_for_combination(
    document: ProjectDocument,
    combination: LoadCombinationDefinition,
) -> tuple[tuple[PlanarForceDefinition, ...], tuple[FreeMomentDefinition, ...]]:
    cases = {case.case_id: case for case in document.load_cases}
    forces: list[PlanarForceDefinition] = []
    moments: list[FreeMomentDefinition] = []
    for term in combination.terms:
        case = cases[term.case_id]
        for force in case.forces:
            forces.append(
                _scale_force(
                    force,
                    term.factor,
                    combination_id=combination.combination_id,
                    case_id=case.case_id,
                )
            )
        for moment in case.free_moments:
            moments.append(
                _scale_moment(
                    moment,
                    term.factor,
                    combination_id=combination.combination_id,
                    case_id=case.case_id,
                )
            )
    return tuple(forces), tuple(moments)


def _find_load_set(
    document: ProjectDocument,
    load_set_id: str,
) -> tuple[LoadSetKind, LoadCaseDefinition | LoadCombinationDefinition]:
    for case in document.load_cases:
        if case.case_id == load_set_id:
            return "case", case
    for combination in document.load_combinations:
        if combination.combination_id == load_set_id:
            return "combination", combination
    raise InvalidProjectError(
        "UNKNOWN_LOAD_SET",
        f"No load case or combination has id {load_set_id!r}.",
    )


@dataclass(frozen=True, slots=True)
class LoadSetTemperature:
    """Design temperature of one load set and where it came from.

    ``conflict`` carries no value: the combined cases disagree and no rule
    chooses one of them. A single temperature could match a stronger
    allowable than the hottest case permits.
    """

    value: Quantity | None
    origin: TemperatureOrigin


def _same_temperature(value: Quantity | None, reference: Quantity) -> bool:
    return value is not None and math.isclose(
        value.convert_to("K").value,
        reference.convert_to("K").value,
        rel_tol=_SAME_TEMPERATURE_REL_TOL,
    )


def load_set_temperature(document: ProjectDocument, load_set_id: str) -> LoadSetTemperature:
    """Resolve the temperature of a case or combination.

    A stated temperature always applies. A case without one has the project
    temperature. A combination without one takes the temperature its cases
    share, because it is the same material state under added load. A stated
    combination temperature that differs from any of its cases is reported as
    such: a cooler one can match a stronger allowable than a hot case permits.
    """

    assessment = document.assessment_input
    project_value = None if assessment is None else assessment.design_temperature
    load_set = _find_load_set(document, load_set_id)[1]
    own = load_set.design_temperature
    if isinstance(load_set, LoadCaseDefinition):
        return LoadSetTemperature(own or project_value, "project" if own is None else "own")
    cases = {case.case_id: case for case in document.load_cases}
    members = [cases[term.case_id] for term in load_set.terms]
    if own is not None:
        same = all(
            _same_temperature(case.design_temperature or project_value, own) for case in members
        )
        return LoadSetTemperature(own, "own" if same else "own_differs_from_cases")
    if all(case.design_temperature is None for case in members):
        return LoadSetTemperature(project_value, "project")
    values = [case.design_temperature or project_value for case in members]
    first = values[0]
    if first is None:
        return LoadSetTemperature(None, "conflict")
    if not all(_same_temperature(value, first) for value in values[1:]):
        return LoadSetTemperature(None, "conflict")
    return LoadSetTemperature(first, "member_cases")


def axial_loads_for_load_set(
    document: ProjectDocument,
    load_set_id: str,
) -> tuple[FastenerAxialLoad, ...] | None:
    """Tension of every fastener in one load set.

    ``None`` means no case of the project states an axial load. Once any case
    states one, a silent case is missing data, not zero tension.
    """

    if not any(case.states_axial_load for case in document.load_cases):
        return None
    load_set = _find_load_set(document, load_set_id)[1]
    if isinstance(load_set, LoadCaseDefinition):
        pairs = [(1.0, load_set)]
    else:
        cases = {case.case_id: case for case in document.load_cases}
        pairs = [(term.factor, cases[term.case_id]) for term in load_set.terms]
    terms = tuple(
        AxialLoadTerm(factor, case.fastener_tensions, case.out_of_plane)
        for factor, case in pairs
    )
    positions = tuple(
        FastenerPosition(
            item.fastener_id,
            item.x.convert_to("mm").value,
            item.y.convert_to("mm").value,
        )
        for item in document.analysis_input.fasteners
    )
    assessment = document.assessment_input
    return distribute_axial_loads(
        terms, positions, () if assessment is None else assessment.heel_axes
    )


def _net_section_tension(
    document: ProjectDocument,
    load_set_id: str,
    section: NetSectionDefinition,
) -> Quantity | None:
    """Tension of an authored net section in one load set, or None when unknown.

    The cases state it and a combination adds ``factor * tension``. The single
    value stored with the section carries no load set, so it serves only a
    project with one. Otherwise a silent case is missing data: the same number
    for a case and for its double would hide a failure. Net compression is
    zero tension.
    """

    load_set = _find_load_set(document, load_set_id)[1]
    if isinstance(load_set, LoadCaseDefinition):
        pairs = [(1.0, load_set)]
    else:
        cases = {case.case_id: case for case in document.load_cases}
        pairs = [(term.factor, cases[term.case_id]) for term in load_set.terms]
    stated: list[tuple[float, Quantity]] = []
    for factor, case in pairs:
        for item in case.net_section_tensions:
            if item.layer_id == section.layer_id:
                stated.append((factor, item.tension))
    if len(stated) == len(pairs):
        total_n = math.fsum(
            factor * tension.convert_to("N").value for factor, tension in stated
        )
        return Quantity(
            value=total_n if total_n > 0.0 else 0.0,
            unit="N",
            provenance=Provenance.DERIVED,
            confidence=min(tension.confidence for _, tension in stated),
            source=f"net-section tension of layer {section.layer_id} in {load_set_id}",
        )
    return section.tension_load if len(load_set_ids(document)) == 1 else None


def _net_sections_for_load_set(
    document: ProjectDocument,
    load_set_id: str,
    sections: tuple[NetSectionDefinition, ...],
) -> tuple[NetSectionDefinition, ...]:
    return tuple(
        replace(item, tension_load=_net_section_tension(document, load_set_id, item))
        if item.tension_source is NetSectionTensionSource.AUTHORED
        else item
        for item in sections
    )


def document_for_load_set(document: ProjectDocument, load_set_id: str) -> ProjectDocument:
    """Copy ``document`` so one load set occupies the legacy analysis lists.

    The copy clears ``load_cases`` and ``load_combinations``. The temperature
    of ``load_set_temperature`` replaces the project one. A temperature
    conflict leaves it empty, so the allowable match is incomplete. Authored
    net sections get the tension of this load set.

    Combination forces and moments are the term-wise scaled case loads, in
    term order and then authored load order, with ids ``<case_id>/<load_id>``.
    This is exact for the linear R0 and R1 models only. Do not use it for a
    non-linear method.
    """

    load_set = _find_load_set(document, load_set_id)[1]
    if isinstance(load_set, LoadCaseDefinition):
        forces = load_set.forces
        moments = load_set.free_moments
    else:
        forces, moments = _forces_for_combination(document, load_set)
    if not forces and not moments:
        raise InvalidProjectError(
            "EMPTY_LOAD_SET",
            (
                f"Load set {load_set_id!r} has no forces and no free moments. "
                "An empty explicit load set is not a solved zero-demand case. "
                "For a tension-only load set, state a zero in-plane force."
            ),
        )
    analysis_input = replace(
        document.analysis_input,
        forces=forces,
        free_moments=moments,
    )
    assessment_input = document.assessment_input
    if assessment_input is not None:
        assessment_input = replace(
            assessment_input,
            design_temperature=load_set_temperature(document, load_set_id).value,
            net_sections=_net_sections_for_load_set(
                document, load_set_id, assessment_input.net_sections
            ),
        )
    return replace(
        document,
        analysis_input=analysis_input,
        assessment_input=assessment_input,
        load_cases=(),
        load_combinations=(),
    )


def _kind_for(document: ProjectDocument, load_set_id: str) -> LoadSetKind:
    if any(case.case_id == load_set_id for case in document.load_cases):
        return "case"
    return "combination"


def solve_load_sets(document: ProjectDocument) -> LoadSetRun:
    """Solve every load set. One domain error is stored on that set and the rest continue."""

    entries: list[LoadSetEntry] = []
    for load_set_id in load_set_ids(document):
        kind = _kind_for(document, load_set_id)
        try:
            derived = document_for_load_set(document, load_set_id)
            bundle = solve_bundle(derived)
        except DomainError as exc:
            entries.append(
                LoadSetEntry(
                    load_set_id=load_set_id,
                    kind=kind,
                    bundle=None,
                    error_code=exc.code,
                    error_message=str(exc),
                )
            )
        else:
            entries.append(
                LoadSetEntry(
                    load_set_id=load_set_id,
                    kind=kind,
                    bundle=bundle,
                    error_code=None,
                    error_message=None,
                )
            )
    return LoadSetRun(
        document=document,
        entries=tuple(entries),
    )


def require_complete_run(document: ProjectDocument, run: LoadSetRun) -> None:
    """Reject a run of another project, revision, content or set of load sets.

    The input hash of a bundle covers the force distribution only. The whole
    document is compared, because strength inputs change the verdict too.
    """

    solved_document = run.document
    disagreements: list[str] = []
    if solved_document.project.project_id != document.project.project_id:
        disagreements.append(
            f"project_id {solved_document.project.project_id!r} "
            f"versus {document.project.project_id!r}"
        )
    if solved_document.input_revision != document.input_revision:
        disagreements.append(
            f"input_revision {solved_document.input_revision} "
            f"versus {document.input_revision}"
        )
    if not disagreements and solved_document != document:
        disagreements.append("the same revision with different inputs")
    solved = tuple(entry.load_set_id for entry in run.entries)
    if solved != load_set_ids(document):
        disagreements.append(f"load sets {solved!r} versus {load_set_ids(document)!r}")
    if disagreements:
        raise ResultIdentityError(
            "STALE_RESULT",
            "Load-set run does not belong to this document: " + "; ".join(disagreements) + ".",
        )


def assess_load_sets(document: ProjectDocument, run: LoadSetRun) -> JointEnvelope:
    """Assess each solved set. The bundle's own identity check stays authoritative.

    A run that is not of this document's load sets is ``STALE_RESULT``.
    An assessment error is stored on that set and does not drop the others.
    """

    require_complete_run(document, run)
    results: list[EnvelopeCaseResult] = []
    for entry in run.entries:
        if entry.bundle is None:
            results.append(
                EnvelopeCaseResult(
                    load_set_id=entry.load_set_id,
                    assessment=None,
                    error_code=entry.error_code,
                )
            )
            continue
        try:
            derived = document_for_load_set(document, entry.load_set_id)
            assessment = assess_joint_bundle(
                derived,
                entry.bundle,
                axial_loads_for_load_set(document, entry.load_set_id),
            )
        except DomainError as exc:
            results.append(
                EnvelopeCaseResult(
                    load_set_id=entry.load_set_id,
                    assessment=None,
                    error_code=exc.code,
                )
            )
            continue
        results.append(
            EnvelopeCaseResult(
                load_set_id=entry.load_set_id,
                assessment=assessment,
                error_code=None,
            )
        )
    return build_envelope(tuple(results))
