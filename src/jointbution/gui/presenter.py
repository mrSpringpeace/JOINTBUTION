"""Qt-free editor session: document edits, freeze identity, and result freshness.

The session owns one immutable ``ProjectDocument`` and the last accepted
run of every load set. It never solves fastener forces. ``prepare_run``
freezes the whole document. ``accept_run`` stores an already computed run and
its envelope only while the document has not changed. The active load set
chooses what is displayed and edited; it never narrows the verdict.
Every stored edit is one undo step.
Allowable policy and embedded snapshots are edited here. Match rows call
``match_allowable`` and do not compute strength. ``fastener_shear_view``
reads an accepted bundle through ``assess_fastener_shear_bundle`` and does
not recompute the shear check. ``joint_assessment_view`` reads the same
bundle through ``assess_joint_bundle`` and copies every required check of
the selected set. It does not interpolate, select a table row, or evaluate
a reserve factor again.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TypedDict

from jointbution.core import (
    DEFAULT_PRELOADED_JOINT_SETTINGS,
    LEGACY_R0_METHOD_ID,
    LEGACY_R0_METHOD_REVISION,
    R0_METHOD_ID,
    R0_METHOD_REVISION,
    R1_METHOD_ID,
    R1_METHOD_REVISION,
    AllowableBasisMode,
    AllowableMatch,
    AllowableMatchRequest,
    AllowableMatchStatus,
    AllowableProperty,
    AllowableRejectionReason,
    AllowableSubjectKind,
    AnalysisSettings,
    AssessmentApplicability,
    AssessmentCheckSet,
    AssessmentCompleteness,
    AssessmentEvaluation,
    AssessmentSettings,
    AssessmentVerdict,
    BoltPreloadDefinition,
    DomainError,
    EmbeddedAllowableSnapshot,
    FastenerAssessmentDefinition,
    FastenerEdgeDistance,
    FastenerKind,
    FastenerShearAssessment,
    FastenerShearPlane,
    FreeMomentDefinition,
    InvalidAssessmentError,
    InvalidQuantityError,
    JointConfiguration,
    JointEnvelope,
    LoadCaseDefinition,
    MaterialFamily,
    MemberDefinition,
    MetalJointAssessmentInput,
    NetSectionDefinition,
    NetSectionGeometry,
    NetSectionReductionSource,
    NetSectionTensionSource,
    PlanarForceDefinition,
    Project,
    ProjectDocument,
    Provenance,
    Quantity,
    RigidPlanarDefinition,
    RigidPlanarFastenerDefinition,
    ShearOutLengthRule,
    ShearPlaneDefinition,
    StackLayerDefinition,
    StatisticalBasis,
    UnitSystem,
    match_allowable,
)
from jointbution.examples import load_example
from jointbution.io.allowable_library_json import load_allowable_library
from jointbution.io.errors import NytxError
from jointbution.io.project_json import load_nytx, save_nytx
from jointbution.orchestration import (
    DEFAULT_CASE_ID,
    FrozenRequest,
    FrozenResultBundle,
    LoadSetRun,
    ResultIdentityError,
    assess_fastener_shear_bundle,
    assess_joint_bundle,
    assess_load_sets,
    axial_loads_for_load_set,
    document_for_load_set,
    embed_allowable_snapshot,
    freeze_request,
    load_set_ids,
    solve_load_sets,
    validate_document,
    with_load_case,
)
from jointbution.reporting.rows import JointCheckRow, canonical_magnitude, joint_rows

BLANK_ID = "BLANK_ID"
DUPLICATE_ID = "DUPLICATE_ID"
EMPTY_FASTENER_GROUP = "EMPTY_FASTENER_GROUP"
FASTENER_ID_MISMATCH = "FASTENER_ID_MISMATCH"
INCOMPLETE_KIND = "INCOMPLETE_KIND"
INCOMPLETE_MATERIAL = "INCOMPLETE_MATERIAL"
INCOMPLETE_MEMBER = "INCOMPLETE_MEMBER"
INCOMPLETE_QUANTITY = "INCOMPLETE_QUANTITY"
INCOMPLETE_THREAD = "INCOMPLETE_THREAD"
INVALID_TOPOLOGY = "INVALID_TOPOLOGY"
MISSING_STIFFNESS = "MISSING_STIFFNESS"
NON_FINITE_VALUE = "NON_FINITE_VALUE"
NON_POSITIVE_STIFFNESS = "NON_POSITIVE_STIFFNESS"
NON_POSITIVE_WEIGHT = "NON_POSITIVE_WEIGHT"
STALE_GUI_RESULT = "STALE_GUI_RESULT"
UNSUPPORTED_METHOD = "UNSUPPORTED_METHOD"
COMBINATION_LOADS_READ_ONLY = "COMBINATION_LOADS_READ_ONLY"
EDGE_NORMAL_WITHOUT_DISTANCE = "EDGE_NORMAL_WITHOUT_DISTANCE"

TOPOLOGY_STATUS_DEFINED = "defined"
TOPOLOGY_STATUS_NEEDS_RECONCILIATION = "needs_reconciliation"
TOPOLOGY_STATUS_NOT_DEFINED = "not_defined"

MATERIAL_FAMILY_VALUES: tuple[MaterialFamily, ...] = tuple(MaterialFamily)
FASTENER_KIND_VALUES: tuple[FastenerKind, ...] = tuple(FastenerKind)

AUTHORABLE_METHOD_IDENTITIES = frozenset(
    {
        (R0_METHOD_ID, R0_METHOD_REVISION),
        (R1_METHOD_ID, R1_METHOD_REVISION),
    }
)
METHOD_COMBO_R0 = R0_METHOD_ID
METHOD_COMBO_R1 = R1_METHOD_ID
METHOD_COMBO_LEGACY = LEGACY_R0_METHOD_ID
METHOD_REVISION_BY_ID = {
    R0_METHOD_ID: R0_METHOD_REVISION,
    R1_METHOD_ID: R1_METHOD_REVISION,
    LEGACY_R0_METHOD_ID: LEGACY_R0_METHOD_REVISION,
}

_UNDO_LIMIT = 100
_DEFAULT_PROJECT_ID = "untitled-joint"
_DEFAULT_PROJECT_NAME = "Untitled joint"
_DEFAULT_FASTENER_HALF_SPAN_MM = 25.0


class GuiError(Exception):
    """Named GUI-domain failure. Session state is left unchanged."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(message)


class StaleGuiResultError(GuiError):
    """A finished run does not match the current in-memory editor identity."""

    def __init__(
        self,
        message: str = "The analysis result does not match the current editor session.",
    ) -> None:
        super().__init__(STALE_GUI_RESULT, message)


@dataclass(frozen=True, slots=True)
class FastenerRow:
    """One fastener table row in canonical millimetres, weight and optional k.

    ``scalar_stiffness_n_per_mm`` is the displayed physical stiffness in N/mm,
    or ``None`` when the optional document field is missing. Callers must pass
    the field explicitly; missing is not inferred from weight or another row.
    """

    fastener_id: str
    x_mm: float
    y_mm: float
    weight: float
    scalar_stiffness_n_per_mm: float | None


@dataclass(frozen=True, slots=True)
class ForceRow:
    """One force table row in canonical newtons and millimetres."""

    load_id: str
    fx_n: float
    fy_n: float
    x_mm: float
    y_mm: float


@dataclass(frozen=True, slots=True)
class MomentRow:
    """One free-moment table row in canonical newton-millimetres."""

    load_id: str
    mz_n_mm: float


@dataclass(frozen=True, slots=True)
class TopologyMemberRow:
    """One member draft row. ``None`` family and blank qualifiers are incomplete."""

    member_id: str
    material_family: MaterialFamily | None
    material_designation: str
    product_form: str
    condition: str
    direction: str


@dataclass(frozen=True, slots=True)
class TopologyLayerRow:
    """One stack-layer draft row. Thickness is canonical millimetres or missing."""

    layer_id: str
    member_id: str
    thickness_mm: float | None


@dataclass(frozen=True, slots=True)
class TopologyPlaneRow:
    """One derived shear-plane draft row. IDs are stable, not translated."""

    shear_plane_id: str
    first_layer_id: str
    second_layer_id: str


@dataclass(frozen=True, slots=True)
class TopologyFastenerRow:
    """One assessment-fastener draft row keyed by a distribution fastener ID."""

    fastener_id: str
    kind: FastenerKind | None
    material_family: MaterialFamily | None
    material_designation: str
    product_form: str
    condition: str
    direction: str
    diameter_mm: float | None
    thread_minor_area_mm2: float | None = None


@dataclass(frozen=True, slots=True)
class TopologyThreadRow:
    """Thread location for one fastener on one named plane. ``None`` is unselected."""

    fastener_id: str
    shear_plane_id: str
    thread_in_shear_plane: bool | None


@dataclass(frozen=True, slots=True)
class TopologyEdgeRow:
    """Hole-centre to part-edge distance for one fastener and one stack layer.

    ``edge_distance_mm`` is the displayed length in millimetres. ``None``
    means the author has not stated a distance. It is not zero.
    """

    fastener_id: str
    layer_id: str
    edge_distance_mm: float | None
    # ``None`` is an empty cell. It clears a stored angle; it is not "unchanged".
    edge_normal_deg: float | None = None


@dataclass(frozen=True, slots=True)
class TopologyNetSectionRow:
    """One stack layer in the net-section draft.

    ``geometry is None`` means the layer has no record. Numeric fields are
    displayed canonical magnitudes. ``None`` is missing, not zero.
    ``holes_in_row`` is a count. ``reduction_factor`` is the authored ``K_R``.
    """

    layer_id: str
    geometry: NetSectionGeometry | None
    gross_width_mm: float | None
    holes_in_row: int | None
    net_area_mm2: float | None
    tension_direction_deg: float | None
    tension_source: NetSectionTensionSource
    tension_load_n: float | None
    reduction_source: NetSectionReductionSource
    reduction_factor: float | None


@dataclass(frozen=True, slots=True)
class TopologyEditorState:
    """Qt-free topology draft. Incomplete fields stay ``None`` or blank."""

    members: tuple[TopologyMemberRow, ...]
    stack_layers: tuple[TopologyLayerRow, ...]
    shear_planes: tuple[TopologyPlaneRow, ...]
    fasteners: tuple[TopologyFastenerRow, ...]
    thread_locations: tuple[TopologyThreadRow, ...]
    design_temperature_c: float | None
    unmatched_assessment_fastener_ids: tuple[str, ...] = ()
    edges: tuple[TopologyEdgeRow, ...] = ()
    # One row per stack layer. An empty tuple is the pre-draft caller path:
    # surviving stored records stay, so a diameter edit still validates them.
    net_sections: tuple[TopologyNetSectionRow, ...] = ()


@dataclass(frozen=True, slots=True)
class TopologyStatus:
    """Read-only topology summary. Computing it must not edit the document."""

    kind: str
    member_count: int
    layer_count: int
    plane_count: int


@dataclass(frozen=True, slots=True)
class AllowableSnapshotRow:
    """One embedded library snapshot. Counts are not strength."""

    snapshot_id: str
    library_id: str
    library_revision: str
    allowable_count: int


@dataclass(frozen=True, slots=True)
class AllowableMatchRow:
    """One ``match_allowable`` request already evaluated for the document.

    ``matched_ids`` are allowable IDs. ``reasons`` is the union of rejection
    reasons in ``AllowableRejectionReason`` declaration order. The row does
    not store the allowable magnitude.
    """

    subject_kind: AllowableSubjectKind
    subject_id: str
    property: AllowableProperty
    status: AllowableMatchStatus
    matched_ids: tuple[str, ...]
    reasons: tuple[AllowableRejectionReason, ...]


@dataclass(frozen=True, slots=True)
class AllowableOverview:
    """Read-only policy, snapshots and match rows. Building it does not edit."""

    settings: AssessmentSettings
    snapshots: tuple[AllowableSnapshotRow, ...]
    matches: tuple[AllowableMatchRow, ...]


@dataclass(frozen=True, slots=True)
class GuiAnalysisJob:
    """Immutable worker payload. Identity is in-memory; no filesystem stamp."""

    run_id: int
    project_id: str
    input_revision: int
    input_hash: str
    method_id: str
    method_revision: str
    request: FrozenRequest
    document: ProjectDocument


def parse_gui_number(text: str, field: str) -> float:
    """Parse a C-decimal finite number. Locale commas are not accepted."""

    if not isinstance(text, str):
        raise GuiError(
            NON_FINITE_VALUE,
            f"{field} must be a finite decimal number.",
        )
    stripped = text.strip()
    if stripped == "" or "," in stripped:
        raise GuiError(
            NON_FINITE_VALUE,
            f"{field} must be a finite decimal number using a decimal point.",
        )
    try:
        value = float(stripped)
    except ValueError as exc:
        raise GuiError(
            NON_FINITE_VALUE,
            f"{field} must be a finite decimal number using a decimal point.",
        ) from exc
    if not math.isfinite(value):
        raise GuiError(
            NON_FINITE_VALUE,
            f"{field} must be a finite decimal number using a decimal point.",
        )
    return value


def parse_gui_optional_number(text: str, field: str) -> float | None:
    """Parse an optional C-decimal number. Blank is missing, never zero."""

    if not isinstance(text, str):
        raise GuiError(
            NON_FINITE_VALUE,
            f"{field} must be a finite decimal number.",
        )
    if text.strip() == "":
        return None
    return parse_gui_number(text, field)


def parse_gui_optional_stiffness(text: str) -> float | None:
    """Parse optional connector stiffness. Blank is missing; a value must be positive."""

    if not isinstance(text, str):
        raise GuiError(
            NON_FINITE_VALUE,
            "scalar_stiffness must be a finite decimal number.",
        )
    if text.strip() == "":
        return None
    value = parse_gui_number(text, "scalar_stiffness")
    if value <= 0.0:
        raise GuiError(
            NON_POSITIVE_STIFFNESS,
            "scalar_stiffness must be a finite number strictly greater than zero.",
        )
    return value


def format_gui_number(value: float) -> str:
    """Format a stored number with a decimal point, independent of locale."""

    if not math.isfinite(value):
        raise GuiError(NON_FINITE_VALUE, "Stored values must be finite.")
    return format(value, ".15g")


SHEAR_VIEW_NO_RESULT = "no_result"
SHEAR_VIEW_NO_TOPOLOGY = "no_topology"
SHEAR_VIEW_ERROR = "error"
SHEAR_VIEW_ASSESSED = "assessed"


@dataclass(frozen=True, slots=True)
class FastenerShearRow:
    """One shear plane in canonical N, mm**2 and MPa.

    ``None`` is an unpublished core field. It is not zero and it is not an
    unlimited reserve factor. ``governing`` repeats the core plane id; this
    row does not choose the minimum again.
    """

    fastener_id: str
    shear_plane_id: str
    configuration: JointConfiguration | None
    thread_in_shear_plane: bool
    plane_load_n: float | None
    shear_area_mm2: float | None
    fsu_mpa: float | None
    allowable_load_n: float | None
    reserve_factor: float | None
    governing: bool
    applicability: AssessmentApplicability
    evaluation: AssessmentEvaluation
    missing_inputs: tuple[str, ...]
    warnings: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class FastenerShearView:
    """Shear panel state. Rows exist only for a completed assessment."""

    kind: str
    rows: tuple[FastenerShearRow, ...]
    completeness: AssessmentCompleteness | None
    verdict: AssessmentVerdict | None
    error_code: str | None


def _shear_rows(assessed: FastenerShearAssessment) -> tuple[FastenerShearRow, ...]:
    rows: list[FastenerShearRow] = []
    for result in assessed.results:
        # The core already names the governing plane, including the first-plane
        # tie. Comparing ids keeps that choice instead of ranking ratios again.
        governing_plane_id = result.governing_shear_plane_id
        for plane in result.planes:
            rows.append(
                FastenerShearRow(
                    fastener_id=result.fastener_id,
                    shear_plane_id=plane.shear_plane_id,
                    configuration=result.configuration,
                    thread_in_shear_plane=plane.thread_in_shear_plane,
                    plane_load_n=canonical_magnitude(plane.plane_load, "N"),
                    shear_area_mm2=canonical_magnitude(plane.shear_area, "mm**2"),
                    fsu_mpa=canonical_magnitude(plane.fsu, "MPa"),
                    allowable_load_n=canonical_magnitude(plane.allowable_load, "N"),
                    reserve_factor=plane.reserve_factor,
                    governing=plane.shear_plane_id == governing_plane_id,
                    applicability=result.check.applicability,
                    evaluation=result.check.evaluation,
                    missing_inputs=result.check.missing_inputs,
                    warnings=result.check.warnings,
                )
            )
    return tuple(rows)


def fastener_shear_view(
    document: ProjectDocument,
    bundle: FrozenResultBundle | None,
) -> FastenerShearView:
    """Project one bundle into shear-plane rows without editing the document.

    NASA-STD-5020B §4.4.1 Eq. 12/13, the plane split and the verdict stay in
    ``assess_fastener_shear_bundle``. A missing bundle is not a failed check.
    A bundle without topology is not an empty pass. ``DomainError`` covers
    both an identity mismatch such as ``STALE_RESULT`` and an assessment
    mismatch such as ``FASTENER_LOAD_MISMATCH``; either one drops the rows.
    """

    if bundle is None:
        return FastenerShearView(SHEAR_VIEW_NO_RESULT, (), None, None, None)
    if document.assessment_input is None:
        return FastenerShearView(SHEAR_VIEW_NO_TOPOLOGY, (), None, None, None)
    try:
        displayed = document_for_displayed_case(document)
        assessed = assess_fastener_shear_bundle(displayed, bundle)
        rows = _shear_rows(assessed)
    except DomainError as exc:
        return FastenerShearView(SHEAR_VIEW_ERROR, (), None, None, exc.code)
    return FastenerShearView(
        SHEAR_VIEW_ASSESSED,
        rows,
        assessed.summary.completeness,
        assessed.summary.verdict,
        None,
    )


JOINT_VIEW_NO_RESULT = "no_result"
JOINT_VIEW_NO_TOPOLOGY = "no_topology"
JOINT_VIEW_ERROR = "error"
JOINT_VIEW_ASSESSED = "assessed"


@dataclass(frozen=True, slots=True)
class JointAssessmentView:
    """Joint panel state for the check set stored on the document."""

    kind: str
    rows: tuple[JointCheckRow, ...]
    completeness: AssessmentCompleteness | None
    verdict: AssessmentVerdict | None
    check_set: AssessmentCheckSet | None
    error_code: str | None


def joint_assessment_view(
    document: ProjectDocument,
    bundle: FrozenResultBundle | None,
    load_set_id: str | None = None,
) -> JointAssessmentView:
    """Project one bundle into the required checks of the stored check set.

    Strength arithmetic, table selection and the verdict stay in
    ``assess_joint_bundle``. A missing bundle is not a failed check. A bundle
    without topology is not an empty pass. ``DomainError`` covers both an
    identity mismatch such as ``STALE_RESULT`` and an assessment mismatch
    such as ``FASTENER_LOAD_MISMATCH``; either one drops the rows.
    """

    check_set = document.assessment_settings.check_set
    if bundle is None:
        return JointAssessmentView(JOINT_VIEW_NO_RESULT, (), None, None, check_set, None)
    if document.assessment_input is None:
        return JointAssessmentView(JOINT_VIEW_NO_TOPOLOGY, (), None, None, check_set, None)
    try:
        displayed = document_for_displayed_case(document, load_set_id)
        shown_id = displayed_load_set_id(document, load_set_id)
        axial_loads = (
            None if shown_id is None else axial_loads_for_load_set(document, shown_id)
        )
        assessed = assess_joint_bundle(displayed, bundle, axial_loads)
        rows = joint_rows(assessed)
    except DomainError as exc:
        return JointAssessmentView(JOINT_VIEW_ERROR, (), None, None, check_set, exc.code)
    return JointAssessmentView(
        JOINT_VIEW_ASSESSED,
        rows,
        assessed.summary.completeness,
        assessed.summary.verdict,
        assessed.check_set,
        None,
    )


def _user_quantity(value: float, unit: str) -> Quantity:
    return Quantity(
        value=value,
        unit=unit,
        provenance=Provenance.USER_PROVIDED,
        confidence=1.0,
    )


def keep_or_user_quantity(existing: Quantity | None, value: float, unit: str) -> Quantity:
    if existing is None:
        return _user_quantity(value, unit)
    try:
        converted = existing.convert_to(unit)
    except InvalidQuantityError:
        return _user_quantity(value, unit)
    # A cell shows 15 digits. The unchanged text must not become a new number.
    if value in {converted.value, float(format_gui_number(converted.value))}:
        return existing
    return _user_quantity(value, unit)


def keep_or_number(existing: float | None, value: float | None) -> float | None:
    """The stored number while its displayed text is unchanged."""

    if existing is None or value is None:
        return value
    return existing if value == float(format_gui_number(existing)) else value


def make_default_si_r0_document() -> ProjectDocument:
    """Deterministic untitled SI R0 document used for File/New."""

    span = _DEFAULT_FASTENER_HALF_SPAN_MM
    fasteners = (
        RigidPlanarFastenerDefinition(
            fastener_id="F001",
            x=_user_quantity(span, "mm"),
            y=_user_quantity(span, "mm"),
            relative_weight=_user_quantity(1.0, "dimensionless"),
        ),
        RigidPlanarFastenerDefinition(
            fastener_id="F002",
            x=_user_quantity(-span, "mm"),
            y=_user_quantity(span, "mm"),
            relative_weight=_user_quantity(1.0, "dimensionless"),
        ),
        RigidPlanarFastenerDefinition(
            fastener_id="F003",
            x=_user_quantity(-span, "mm"),
            y=_user_quantity(-span, "mm"),
            relative_weight=_user_quantity(1.0, "dimensionless"),
        ),
        RigidPlanarFastenerDefinition(
            fastener_id="F004",
            x=_user_quantity(span, "mm"),
            y=_user_quantity(-span, "mm"),
            relative_weight=_user_quantity(1.0, "dimensionless"),
        ),
    )
    return ProjectDocument(
        project=Project(
            project_id=_DEFAULT_PROJECT_ID,
            name=_DEFAULT_PROJECT_NAME,
            part_designation=None,
            drawing_number=None,
            revision=None,
            notes=None,
            unit_system=UnitSystem.SI,
        ),
        input_revision=0,
        analysis_settings=AnalysisSettings(
            method_id=R0_METHOD_ID,
            method_revision=R0_METHOD_REVISION,
        ),
        analysis_input=RigidPlanarDefinition(
            fasteners=fasteners,
            forces=(
                PlanarForceDefinition(
                    load_id="L001",
                    fx=_user_quantity(0.0, "N"),
                    fy=_user_quantity(0.0, "N"),
                    x=_user_quantity(0.0, "mm"),
                    y=_user_quantity(0.0, "mm"),
                ),
            ),
            free_moments=(
                FreeMomentDefinition(
                    load_id="M001",
                    mz=_user_quantity(0.0, "N*mm"),
                ),
            ),
        ),
    )


def _require_id(value: str, field: str) -> str:
    if not isinstance(value, str) or value.strip() == "" or value != value.strip():
        raise GuiError(
            BLANK_ID,
            f"{field} must be a non-empty identifier without edge whitespace.",
        )
    return value


def _require_finite(value: object, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise GuiError(NON_FINITE_VALUE, f"{field} must be a finite number.")
    number = float(value)
    if not math.isfinite(number):
        raise GuiError(NON_FINITE_VALUE, f"{field} must be a finite number.")
    return number


def _require_positive_weight(value: object, field: str) -> float:
    number = _require_finite(value, field)
    if number <= 0.0:
        raise GuiError(
            NON_POSITIVE_WEIGHT,
            f"{field} must be a finite number strictly greater than zero.",
        )
    return number


def _require_positive_stiffness(value: object, field: str) -> float:
    number = _require_finite(value, field)
    if number <= 0.0:
        raise GuiError(
            NON_POSITIVE_STIFFNESS,
            f"{field} must be a finite number strictly greater than zero.",
        )
    return number


def _is_r1_identity(settings: AnalysisSettings) -> bool:
    return (settings.method_id, settings.method_revision) == (
        R1_METHOD_ID,
        R1_METHOD_REVISION,
    )


def _build_scalar_stiffness(
    previous: Quantity | None,
    value: float | None,
    *,
    required: bool,
) -> Quantity | None:
    if value is None:
        if required:
            raise GuiError(
                MISSING_STIFFNESS,
                (
                    "Every connector must have a finite positive scalar stiffness "
                    "before R1 can be used. Stiffness is not derived from weight."
                ),
            )
        return None
    number = _require_positive_stiffness(value, "scalar_stiffness")
    return keep_or_user_quantity(previous, number, "N/mm")


def _require_positive_physical_stiffnesses(
    fasteners: Sequence[RigidPlanarFastenerDefinition],
) -> None:
    for item in fasteners:
        if item.scalar_stiffness is None:
            raise GuiError(
                MISSING_STIFFNESS,
                (
                    "Every connector must have a finite positive scalar stiffness "
                    "before R1 can be used. Stiffness is not derived from weight."
                ),
            )
        try:
            converted = item.scalar_stiffness.convert_to("N/mm")
        except InvalidQuantityError as exc:
            raise GuiError(
                NON_FINITE_VALUE,
                "scalar_stiffness must be convertible to N/mm.",
            ) from exc
        if converted.value <= 0.0:
            raise GuiError(
                NON_POSITIVE_STIFFNESS,
                "scalar_stiffness must be a finite number strictly greater than zero.",
            )


def _require_non_empty_text(value: str, field: str) -> str:
    if not isinstance(value, str) or value.strip() == "" or value != value.strip():
        raise GuiError(
            BLANK_ID,
            f"{field} must be a non-empty string without edge whitespace.",
        )
    return value


def next_numbered_id(prefix: str, existing: Sequence[str]) -> str:
    """Return the next unused ``{prefix}001``-style identifier."""

    taken = set(existing)
    index = 1
    while True:
        candidate = f"{prefix}{index:03d}"
        if candidate not in taken:
            return candidate
        index += 1


def _blank_fastener_row(fastener_id: str) -> TopologyFastenerRow:
    return TopologyFastenerRow(
        fastener_id=fastener_id,
        kind=None,
        material_family=None,
        material_designation="",
        product_form="",
        condition="",
        direction="",
        diameter_mm=None,
        thread_minor_area_mm2=None,
    )


def _displayed_quantity_value(quantity: Quantity, unit: str, field: str) -> float:
    try:
        return quantity.convert_to(unit).value
    except InvalidQuantityError as exc:
        raise GuiError(
            NON_FINITE_VALUE,
            f"{field} must be convertible to {unit}.",
        ) from exc


def _displayed_optional_area(quantity: Quantity | None) -> float | None:
    if quantity is None:
        return None
    return _displayed_quantity_value(quantity, "mm^2", "thread_minor_area")


def _fastener_row_from_definition(item: FastenerAssessmentDefinition) -> TopologyFastenerRow:
    return TopologyFastenerRow(
        fastener_id=item.fastener_id,
        kind=item.kind,
        material_family=item.material_family,
        material_designation=item.material_designation,
        product_form=item.product_form,
        condition=item.condition,
        direction=item.direction,
        diameter_mm=_displayed_quantity_value(item.diameter, "mm", "diameter"),
        thread_minor_area_mm2=_displayed_optional_area(item.thread_minor_area),
    )


def _thread_map_from_assessment(
    assessment: MetalJointAssessmentInput,
) -> dict[tuple[str, str], bool]:
    mapped: dict[tuple[str, str], bool] = {}
    for fastener in assessment.fasteners:
        for plane in fastener.shear_planes:
            mapped[(fastener.fastener_id, plane.shear_plane_id)] = plane.thread_in_shear_plane
    return mapped


def _displayed_optional_quantity(
    quantity: Quantity | None,
    unit: str,
    field: str,
) -> float | None:
    if quantity is None:
        return None
    return _displayed_quantity_value(quantity, unit, field)


def _displayed_matches_quantity(
    existing: Quantity | None,
    value: float | None,
    unit: str,
) -> bool:
    """True when the editor float is the stored quantity after conversion.

    Both missing matches. A quantity stored in another unit matches only
    when conversion reproduces the displayed float exactly, so an untouched
    inch length or radian angle keeps its object.
    """

    if value is None:
        return existing is None
    if existing is None:
        return False
    try:
        return existing.convert_to(unit).value == value
    except InvalidQuantityError:
        return False


def _edge_rows_for_draft(
    assessment: MetalJointAssessmentInput,
    fasteners: tuple[TopologyFastenerRow, ...],
    layers: tuple[StackLayerDefinition, ...],
) -> tuple[TopologyEdgeRow, ...]:
    """One displayed row per distribution fastener and stack layer.

    The stored distance is converted to millimetres and a stored angle to
    degrees. A layer without a stored distance stays ``None``. Fasteners
    that are not in the assessment draft stay empty as well.
    """

    stored_distance: dict[tuple[str, str], float] = {}
    stored_angle: dict[tuple[str, str], float | None] = {}
    for fastener in assessment.fasteners:
        for item in fastener.edge_distances:
            key = (fastener.fastener_id, item.layer_id)
            stored_distance[key] = _displayed_quantity_value(
                item.edge_distance,
                "mm",
                "edge_distance",
            )
            stored_angle[key] = _displayed_optional_quantity(
                item.edge_normal_angle,
                "deg",
                "edge_normal_angle",
            )
    return tuple(
        TopologyEdgeRow(
            fastener_id=fastener.fastener_id,
            layer_id=layer.layer_id,
            edge_distance_mm=stored_distance.get((fastener.fastener_id, layer.layer_id)),
            edge_normal_deg=stored_angle.get((fastener.fastener_id, layer.layer_id)),
        )
        for fastener in fasteners
        for layer in layers
    )


def _reconciled_edge_rows(
    state: TopologyEditorState,
    layer_ids: tuple[str, ...],
) -> tuple[TopologyEdgeRow, ...]:
    """Keep displayed distances and angles for pairs that still exist.

    The first row for a pair wins. A removed fastener or layer disappears.
    A new layer is an empty cell, not zero.
    """

    previous: dict[tuple[str, str], tuple[float | None, float | None]] = {}
    for row in state.edges:
        key = (row.fastener_id, row.layer_id)
        if key not in previous:
            previous[key] = (row.edge_distance_mm, row.edge_normal_deg)
    rows: list[TopologyEdgeRow] = []
    for fastener in state.fasteners:
        for layer_id in layer_ids:
            distance_mm, normal_degrees = previous.get(
                (fastener.fastener_id, layer_id),
                (None, None),
            )
            rows.append(
                TopologyEdgeRow(
                    fastener_id=fastener.fastener_id,
                    layer_id=layer_id,
                    edge_distance_mm=distance_mm,
                    edge_normal_deg=normal_degrees,
                )
            )
    return tuple(rows)


def _edge_distances_from_state(
    fastener_id: str,
    state: TopologyEditorState,
    layer_ids: tuple[str, ...],
    previous: FastenerAssessmentDefinition | None,
) -> tuple[FastenerEdgeDistance, ...]:
    """Write authored distances and angles in stack order.

    An empty distance with an empty angle is omitted. An angle on a row
    whose distance is empty is ``EDGE_NORMAL_WITHOUT_DISTANCE`` and does
    not write a record. An unchanged displayed distance and angle keep the
    stored record, including an inch distance and a radian angle. A changed
    distance becomes a user-provided millimetre quantity. A changed angle
    becomes a user-provided degree quantity. An empty angle clears a stored
    angle; a distance-only edit must therefore carry the displayed angle.
    """

    layer_set = set(layer_ids)
    seen: dict[str, tuple[float | None, float | None]] = {}
    for row in state.edges:
        if row.fastener_id != fastener_id or row.layer_id not in layer_set:
            continue
        if row.layer_id in seen:
            raise GuiError(
                DUPLICATE_ID,
                "Each layer can have only one edge distance on a fastener.",
            )
        seen[row.layer_id] = (row.edge_distance_mm, row.edge_normal_deg)
    previous_by_layer: dict[str, FastenerEdgeDistance] = {}
    if previous is not None:
        for item in previous.edge_distances:
            if item.layer_id not in previous_by_layer:
                previous_by_layer[item.layer_id] = item
    built: list[FastenerEdgeDistance] = []
    for layer_id in layer_ids:
        if layer_id not in seen:
            continue
        distance_mm, normal_degrees = seen[layer_id]
        if distance_mm is None:
            if normal_degrees is not None:
                raise GuiError(
                    EDGE_NORMAL_WITHOUT_DISTANCE,
                    "An edge-normal angle requires an edge distance on the same row.",
                )
            continue
        existing = previous_by_layer.get(layer_id)
        kept_distance = keep_or_user_quantity(
            None if existing is None else existing.edge_distance,
            _require_finite(distance_mm, "edge_distance"),
            "mm",
        )
        if normal_degrees is None:
            kept_angle = None
        else:
            stored_angle = None if existing is None else existing.edge_normal_angle
            kept_angle = keep_or_user_quantity(
                stored_angle,
                _require_finite(normal_degrees, "edge_normal_angle"),
                "deg",
            )
        if (
            existing is not None
            and kept_distance is existing.edge_distance
            and kept_angle is existing.edge_normal_angle
        ):
            built.append(existing)
        else:
            built.append(
                FastenerEdgeDistance(
                    layer_id=layer_id,
                    edge_distance=kept_distance,
                    edge_normal_angle=kept_angle,
                )
            )
    return tuple(built)


def blank_net_section_row(layer_id: str) -> TopologyNetSectionRow:
    """Default draft for a layer that has no stored net-section record.

    Geometry stays unset. Tension is the sum of fastener loads and ``K_R``
    is ECSS Figure 9-16 curve 1, so choosing a geometry later does not
    invent a numeric width, count, area or force.
    """

    return TopologyNetSectionRow(
        layer_id=layer_id,
        geometry=None,
        gross_width_mm=None,
        holes_in_row=None,
        net_area_mm2=None,
        tension_direction_deg=None,
        tension_source=NetSectionTensionSource.FASTENER_LOAD_SUM,
        tension_load_n=None,
        reduction_source=NetSectionReductionSource.ECSS_CURVE_1,
        reduction_factor=None,
    )


def _net_section_row_from_definition(item: NetSectionDefinition) -> TopologyNetSectionRow:
    return TopologyNetSectionRow(
        layer_id=item.layer_id,
        geometry=item.geometry,
        gross_width_mm=_displayed_optional_quantity(item.gross_width, "mm", "gross_width"),
        holes_in_row=item.holes_in_row,
        net_area_mm2=_displayed_optional_quantity(item.net_area, "mm**2", "net_area"),
        tension_direction_deg=_displayed_optional_quantity(
            item.tension_direction_angle,
            "deg",
            "tension_direction_angle",
        ),
        tension_source=item.tension_source,
        tension_load_n=_displayed_optional_quantity(item.tension_load, "N", "tension_load"),
        reduction_source=item.reduction_source,
        reduction_factor=item.reduction_factor,
    )


def _net_section_rows_for_draft(
    assessment: MetalJointAssessmentInput,
) -> tuple[TopologyNetSectionRow, ...]:
    """One row per stack layer, in stack order.

    A layer without a stored record is a blank row. ``geometry is None``
    on that row means the accepted topology still has no record.
    """

    stored = {item.layer_id: item for item in assessment.net_sections}
    return tuple(
        _net_section_row_from_definition(stored[layer.layer_id])
        if layer.layer_id in stored
        else blank_net_section_row(layer.layer_id)
        for layer in assessment.stack_layers
    )


def topology_editor_state_from_document(document: ProjectDocument) -> TopologyEditorState:
    """Build a draft from authored topology and current distribution fastener IDs.

    Matching uses exact stable IDs only. A current distribution fastener without
    an assessment row becomes a blank incomplete draft. Assessment fasteners
    absent from the distribution group are reported, never remapped.
    """

    distribution_ids = tuple(item.fastener_id for item in document.analysis_input.fasteners)
    assessment = document.assessment_input
    if assessment is None:
        return TopologyEditorState(
            members=(),
            stack_layers=(),
            shear_planes=(),
            fasteners=tuple(_blank_fastener_row(fastener_id) for fastener_id in distribution_ids),
            thread_locations=(),
            design_temperature_c=None,
            unmatched_assessment_fastener_ids=(),
        )

    assessment_by_id = {item.fastener_id: item for item in assessment.fasteners}
    distribution_id_set = set(distribution_ids)
    unmatched = tuple(
        item.fastener_id
        for item in assessment.fasteners
        if item.fastener_id not in distribution_id_set
    )
    fasteners = tuple(
        _fastener_row_from_definition(assessment_by_id[fastener_id])
        if fastener_id in assessment_by_id
        else _blank_fastener_row(fastener_id)
        for fastener_id in distribution_ids
    )
    planes = tuple(
        TopologyPlaneRow(
            shear_plane_id=plane.shear_plane_id,
            first_layer_id=plane.first_layer_id,
            second_layer_id=plane.second_layer_id,
        )
        for plane in assessment.shear_planes
    )
    previous_threads = _thread_map_from_assessment(assessment)
    thread_locations = tuple(
        TopologyThreadRow(
            fastener_id=fastener.fastener_id,
            shear_plane_id=plane.shear_plane_id,
            thread_in_shear_plane=previous_threads.get(
                (fastener.fastener_id, plane.shear_plane_id)
            ),
        )
        for fastener in fasteners
        for plane in planes
    )
    temperature = assessment.design_temperature
    return TopologyEditorState(
        members=tuple(
            TopologyMemberRow(
                member_id=member.member_id,
                material_family=member.material_family,
                material_designation=member.material_designation,
                product_form=member.product_form,
                condition=member.condition,
                direction=member.direction,
            )
            for member in assessment.members
        ),
        stack_layers=tuple(
            TopologyLayerRow(
                layer_id=layer.layer_id,
                member_id=layer.member_id,
                thickness_mm=_displayed_quantity_value(layer.thickness, "mm", "thickness"),
            )
            for layer in assessment.stack_layers
        ),
        shear_planes=planes,
        fasteners=fasteners,
        thread_locations=thread_locations,
        design_temperature_c=(
            None
            if temperature is None
            else _displayed_quantity_value(temperature, "degC", "design_temperature")
        ),
        unmatched_assessment_fastener_ids=unmatched,
        edges=_edge_rows_for_draft(assessment, fasteners, assessment.stack_layers),
        net_sections=_net_section_rows_for_draft(assessment),
    )


def assessment_topology_status(document: ProjectDocument) -> TopologyStatus:
    """Summarize topology presence and fastener-ID agreement. Read-only."""

    assessment = document.assessment_input
    if assessment is None:
        return TopologyStatus(TOPOLOGY_STATUS_NOT_DEFINED, 0, 0, 0)
    member_count = len(assessment.members)
    layer_count = len(assessment.stack_layers)
    plane_count = len(assessment.shear_planes)
    distribution_ids = tuple(item.fastener_id for item in document.analysis_input.fasteners)
    assessment_ids = tuple(item.fastener_id for item in assessment.fasteners)
    kind = (
        TOPOLOGY_STATUS_DEFINED
        if assessment_ids == distribution_ids
        else TOPOLOGY_STATUS_NEEDS_RECONCILIATION
    )
    return TopologyStatus(kind, member_count, layer_count, plane_count)


def next_snapshot_id(document: ProjectDocument) -> str:
    """Return the next unused ``SNAP001``-style embedded snapshot id."""

    return next_numbered_id(
        "SNAP",
        tuple(item.snapshot_id for item in document.embedded_library_snapshots),
    )


def allowable_status_summary(
    document: ProjectDocument,
) -> tuple[int, int, AllowableBasisMode]:
    """Return snapshot count, allowable count and basis mode for a status label.

    The counts are the embedded records only. They are not a strength result.
    """

    snapshots = document.embedded_library_snapshots
    allowable_count = sum(len(item.allowables) for item in snapshots)
    return (
        len(snapshots),
        allowable_count,
        document.assessment_settings.allowable_basis_mode,
    )


def _properties_in_snapshots(
    snapshots: tuple[EmbeddedAllowableSnapshot, ...],
) -> tuple[AllowableProperty, ...]:
    """Distinct claim properties in ``AllowableProperty`` declaration order."""

    present = {
        allowable.property
        for snapshot in snapshots
        for allowable in snapshot.allowables
    }
    return tuple(item for item in AllowableProperty if item in present)


def _reason_union(match: AllowableMatch) -> tuple[AllowableRejectionReason, ...]:
    """Union of rejection reasons in declaration order. Magnitude is not read."""

    found = {reason for rejection in match.rejections for reason in rejection.reasons}
    return tuple(reason for reason in AllowableRejectionReason if reason in found)


def _match_row(
    document: ProjectDocument,
    assessment: MetalJointAssessmentInput,
    subject_kind: AllowableSubjectKind,
    subject_id: str,
    property_name: AllowableProperty,
) -> AllowableMatchRow:
    """One subject/property row. Every rule stays inside ``match_allowable``."""

    match = match_allowable(
        AllowableMatchRequest(subject_kind, subject_id, property_name),
        assessment,
        document.assessment_settings,
        document.embedded_library_snapshots,
    )
    return AllowableMatchRow(
        subject_kind=subject_kind,
        subject_id=subject_id,
        property=property_name,
        status=match.status,
        matched_ids=tuple(item.allowable_id for item in match.matched),
        reasons=_reason_union(match),
    )


def _match_rows(
    document: ProjectDocument,
    assessment: MetalJointAssessmentInput,
) -> tuple[AllowableMatchRow, ...]:
    """Material-stress properties get layers then fasteners. System capacity does not.

    ``system_capacity`` has no member-layer request: the matcher rejects that
    pair. Every other property present in
    the snapshots is a material stress and is asked for each stack layer,
    then each assessment fastener.
    """

    rows: list[AllowableMatchRow] = []
    fastener_only = {AllowableProperty.SYSTEM_CAPACITY}
    for property_name in _properties_in_snapshots(document.embedded_library_snapshots):
        subjects: list[tuple[AllowableSubjectKind, str]] = []
        if property_name not in fastener_only:
            subjects.extend(
                (AllowableSubjectKind.MEMBER_LAYER, layer.layer_id)
                for layer in assessment.stack_layers
            )
        subjects.extend(
            (AllowableSubjectKind.FASTENER, fastener.fastener_id)
            for fastener in assessment.fasteners
        )
        for subject_kind, subject_id in subjects:
            rows.append(
                _match_row(
                    document,
                    assessment,
                    subject_kind,
                    subject_id,
                    property_name,
                )
            )
    return tuple(rows)


def allowable_overview(document: ProjectDocument) -> AllowableOverview:
    """Read policy, snapshots and match rows without editing the document.

    Rows exist only when authored topology and at least one snapshot are both
    present. Properties come from the embedded claims, not from a fixed list.
    """

    snapshots = tuple(
        AllowableSnapshotRow(
            snapshot_id=item.snapshot_id,
            library_id=item.library_id,
            library_revision=item.library_revision,
            allowable_count=len(item.allowables),
        )
        for item in document.embedded_library_snapshots
    )
    assessment = document.assessment_input
    if assessment is None or not document.embedded_library_snapshots:
        matches: tuple[AllowableMatchRow, ...] = ()
    else:
        matches = _match_rows(document, assessment)
    return AllowableOverview(
        settings=document.assessment_settings,
        snapshots=snapshots,
        matches=matches,
    )


def _unique_required_ids(values: Sequence[str], field: str) -> tuple[str, ...]:
    identifiers = [_require_id(value, field) for value in values]
    if len(identifiers) != len(set(identifiers)):
        raise GuiError(DUPLICATE_ID, f"{field} values must be unique.")
    return tuple(identifiers)


def reconcile_topology_planes(state: TopologyEditorState) -> TopologyEditorState:
    """Rebuild adjacent-plane IDs after a stack edit.

    A stored plane ID is reused only for the same oriented layer pair. A new
    pair receives the next unused ``SP001``-style ID. Thread values survive
    only when both the fastener ID and a reused plane ID still match; a new
    interface stays visibly unselected.
    """

    layer_ids = _unique_required_ids(
        tuple(layer.layer_id for layer in state.stack_layers),
        "layer_id",
    )
    pair_to_id: dict[tuple[str, str], str] = {}
    for plane in state.shear_planes:
        pair = (plane.first_layer_id, plane.second_layer_id)
        plane_id = plane.shear_plane_id
        if (
            pair not in pair_to_id
            and isinstance(plane_id, str)
            and plane_id.strip() != ""
            and plane_id == plane_id.strip()
        ):
            pair_to_id[pair] = plane_id

    expected_pairs = tuple(
        (layer_ids[index], layer_ids[index + 1]) for index in range(len(layer_ids) - 1)
    )
    # A shear-plane ID is part of the authored identity of one physical
    # interface. Keep every valid stored ID reserved, including interfaces
    # removed by the current stack edit, so a new pair cannot silently inherit
    # an old interface identity.
    reserved_ids: list[str] = []
    for plane in state.shear_planes:
        plane_id = plane.shear_plane_id
        if (
            isinstance(plane_id, str)
            and plane_id.strip() != ""
            and plane_id == plane_id.strip()
            and plane_id not in reserved_ids
        ):
            reserved_ids.append(plane_id)

    assigned_ids: list[str] = []
    reused_ids: set[str] = set()
    planes: list[TopologyPlaneRow] = []
    for first_layer_id, second_layer_id in expected_pairs:
        existing_id = pair_to_id.get((first_layer_id, second_layer_id))
        if existing_id is not None and existing_id not in assigned_ids:
            plane_id = existing_id
            reused_ids.add(existing_id)
        else:
            plane_id = next_numbered_id("SP", (*reserved_ids, *assigned_ids))
        assigned_ids.append(plane_id)
        planes.append(
            TopologyPlaneRow(
                shear_plane_id=plane_id,
                first_layer_id=first_layer_id,
                second_layer_id=second_layer_id,
            )
        )

    previous_threads = {
        (row.fastener_id, row.shear_plane_id): row.thread_in_shear_plane
        for row in state.thread_locations
    }
    thread_locations = tuple(
        TopologyThreadRow(
            fastener_id=fastener.fastener_id,
            shear_plane_id=plane.shear_plane_id,
            thread_in_shear_plane=(
                previous_threads.get((fastener.fastener_id, plane.shear_plane_id))
                if plane.shear_plane_id in reused_ids
                else None
            ),
        )
        for fastener in state.fasteners
        for plane in planes
    )
    return TopologyEditorState(
        members=state.members,
        stack_layers=state.stack_layers,
        shear_planes=tuple(planes),
        fasteners=state.fasteners,
        thread_locations=thread_locations,
        design_temperature_c=state.design_temperature_c,
        unmatched_assessment_fastener_ids=state.unmatched_assessment_fastener_ids,
        edges=_reconciled_edge_rows(state, layer_ids),
        net_sections=state.net_sections,
    )


def _require_material_draft(
    *,
    material_family: MaterialFamily | None,
    material_designation: str,
    product_form: str,
    condition: str,
    direction: str,
) -> tuple[MaterialFamily, str, str, str, str]:
    if not isinstance(material_family, MaterialFamily):
        raise GuiError(INCOMPLETE_MATERIAL, "A material family must be selected.")
    for field, value in (
        ("material_designation", material_designation),
        ("product_form", product_form),
        ("condition", condition),
        ("direction", direction),
    ):
        if not isinstance(value, str) or value.strip() == "" or value != value.strip():
            raise GuiError(
                INCOMPLETE_MATERIAL,
                f"{field} must be a non-empty string without edge whitespace.",
            )
    return (
        material_family,
        material_designation,
        product_form,
        condition,
        direction,
    )


def _require_kind(kind: FastenerKind | None) -> FastenerKind:
    if not isinstance(kind, FastenerKind):
        raise GuiError(INCOMPLETE_KIND, "A fastener kind must be selected.")
    return kind


def _require_member_reference(member_id: str) -> str:
    if not isinstance(member_id, str) or member_id.strip() == "" or member_id != member_id.strip():
        raise GuiError(
            INCOMPLETE_MEMBER,
            "Each stack layer must reference a declared member ID.",
        )
    return member_id


def _require_present_quantity(value: float | None, field: str) -> float:
    if value is None:
        raise GuiError(
            INCOMPLETE_QUANTITY,
            f"{field} must be a finite number strictly greater than zero.",
        )
    return _require_finite(value, field)


def _wrap_assessment_error(exc: InvalidAssessmentError) -> GuiError:
    return GuiError(exc.code, str(exc))


def _thread_choice_map(
    state: TopologyEditorState,
) -> dict[tuple[str, str], bool]:
    mapped: dict[tuple[str, str], bool] = {}
    for row in state.thread_locations:
        key = (row.fastener_id, row.shear_plane_id)
        if key in mapped:
            raise GuiError(DUPLICATE_ID, "Thread location rows must be unique.")
        if row.thread_in_shear_plane is None:
            raise GuiError(
                INCOMPLETE_THREAD,
                "Every fastener and shear plane must have an explicit shank or thread choice.",
            )
        mapped[key] = row.thread_in_shear_plane
    return mapped


def _optional_user_quantity(
    existing: Quantity | None,
    value: float | None,
    unit: str,
    field: str,
) -> Quantity | None:
    if value is None:
        return None
    return keep_or_user_quantity(existing, _require_finite(value, field), unit)


def _normalized_net_section_fields(
    row: TopologyNetSectionRow,
) -> tuple[
    float | None,
    int | None,
    float | None,
    float | None,
    float | None,
    float | None,
] | None:
    """Fields the selected geometry and sources are allowed to store.

    ``None`` means the row authors no record. Forbidden cells are dropped
    here so a stale width, count, area or direction cannot raise
    ``NET_SECTION_FIELD_NOT_APPLICABLE``.
    """

    geometry = row.geometry
    if geometry is None:
        return None
    width = row.gross_width_mm
    holes = row.holes_in_row
    area = row.net_area_mm2
    direction = row.tension_direction_deg
    if geometry is NetSectionGeometry.STRAIGHT_ROW:
        area = None
        direction = None
    elif geometry is NetSectionGeometry.STAGGERED_PATHS:
        holes = None
        area = None
    else:
        holes = None
        direction = None
    tension = (
        row.tension_load_n
        if row.tension_source is NetSectionTensionSource.AUTHORED
        else None
    )
    factor = (
        row.reduction_factor
        if row.reduction_source is NetSectionReductionSource.AUTHORED
        else None
    )
    return (width, holes, area, direction, tension, factor)


def _net_section_unchanged(row: TopologyNetSectionRow, item: NetSectionDefinition) -> bool:
    fields = _normalized_net_section_fields(row)
    if fields is None:
        return False
    width, holes, area, direction, tension, factor = fields
    return (
        row.layer_id == item.layer_id
        and row.geometry is item.geometry
        and row.tension_source is item.tension_source
        and row.reduction_source is item.reduction_source
        and _displayed_matches_quantity(item.gross_width, width, "mm")
        and holes == item.holes_in_row
        and _displayed_matches_quantity(item.net_area, area, "mm**2")
        and _displayed_matches_quantity(item.tension_direction_angle, direction, "deg")
        and _displayed_matches_quantity(item.tension_load, tension, "N")
        and factor == item.reduction_factor
    )


def _net_section_from_row(
    row: TopologyNetSectionRow,
    previous: NetSectionDefinition | None,
) -> NetSectionDefinition:
    fields = _normalized_net_section_fields(row)
    if fields is None or row.geometry is None:
        raise GuiError(
            "INVALID_NET_SECTION_GEOMETRY",
            "A net-section record requires a geometry.",
        )
    width, holes, area, direction, tension, factor = fields
    same_layer = previous is not None and previous.layer_id == row.layer_id
    stored = previous if same_layer else None
    return NetSectionDefinition(
        layer_id=row.layer_id,
        geometry=row.geometry,
        tension_source=row.tension_source,
        reduction_source=row.reduction_source,
        gross_width=_optional_user_quantity(
            None if stored is None else stored.gross_width,
            width,
            "mm",
            "gross_width",
        ),
        holes_in_row=holes,
        net_area=_optional_user_quantity(
            None if stored is None else stored.net_area,
            area,
            "mm**2",
            "net_area",
        ),
        tension_direction_angle=_optional_user_quantity(
            None if stored is None else stored.tension_direction_angle,
            direction,
            "deg",
            "tension_direction_angle",
        ),
        tension_load=_optional_user_quantity(
            None if stored is None else stored.tension_load,
            tension,
            "N",
            "tension_load",
        ),
        reduction_factor=factor,
    )


def _net_sections_from_state(
    state: TopologyEditorState,
    layer_ids: tuple[str, ...],
    previous: MetalJointAssessmentInput | None,
) -> tuple[NetSectionDefinition, ...]:
    """Write net-section records in stack order.

    An empty draft tuple keeps the previous records of layers that still
    exist. That path is what a caller uses when it never filled the draft,
    including a diameter change that must still raise
    ``NET_SECTION_HOLES_EXCEED_WIDTH`` for a stored straight row. A draft
    that contains rows writes those rows: ``geometry is None`` omits the
    record, a removed layer is ignored, and an unchanged row returns the
    stored ``NetSectionDefinition`` object.
    """

    previous_sections = () if previous is None else previous.net_sections
    surviving = set(layer_ids)
    if not state.net_sections:
        return tuple(item for item in previous_sections if item.layer_id in surviving)
    by_layer: dict[str, TopologyNetSectionRow] = {}
    for row in state.net_sections:
        if row.layer_id not in surviving:
            continue
        if row.layer_id in by_layer:
            raise GuiError(
                "DUPLICATE_NET_SECTION_LAYER",
                "Each stack layer can have only one net-section definition.",
            )
        by_layer[row.layer_id] = row
    previous_by_layer = {item.layer_id: item for item in previous_sections}
    built: list[NetSectionDefinition] = []
    for layer_id in layer_ids:
        draft = by_layer.get(layer_id)
        if draft is None or draft.geometry is None:
            continue
        stored = previous_by_layer.get(layer_id)
        if stored is not None and _net_section_unchanged(draft, stored):
            built.append(stored)
        else:
            built.append(_net_section_from_row(draft, stored))
    return tuple(built)


class _TensionInputs(TypedDict, total=False):
    hole_diameter: Quantity | None
    thread_tensile_area: Quantity | None
    preload_max: Quantity | None
    joint_load_fraction: float | None
    preload: BoltPreloadDefinition | None


def _kept_tension_inputs(
    previous: FastenerAssessmentDefinition | None,
    kind: FastenerKind,
) -> _TensionInputs:
    """Hole and tension inputs of the stored fastener.

    A fastener changed to a rivet keeps its hole. Thread area, preload and
    load fraction have no meaning on a rivet and are dropped.
    """

    if previous is None:
        return {}
    kept: _TensionInputs = {"hole_diameter": previous.hole_diameter}
    if kind is not FastenerKind.RIVET:
        kept["thread_tensile_area"] = previous.thread_tensile_area
        kept["preload_max"] = previous.preload_max
        kept["joint_load_fraction"] = previous.joint_load_fraction
        kept["preload"] = previous.preload
    return kept


def _cases_for_layers(
    cases: tuple[LoadCaseDefinition, ...],
    assessment: MetalJointAssessmentInput | None,
) -> tuple[LoadCaseDefinition, ...]:
    """Keep the case tensions only of sections that still read them.

    A removed or renamed layer, a summed tension and a tension typed into the
    topology all drop them, so no hidden value can come back later.
    """

    kept = (
        set()
        if assessment is None
        else {
            item.layer_id
            for item in assessment.net_sections
            if item.tension_source is NetSectionTensionSource.AUTHORED
            and item.tension_load is None
        }
    )
    return tuple(
        replace(
            case,
            net_section_tensions=tuple(
                item for item in case.net_section_tensions if item.layer_id in kept
            ),
        )
        for case in cases
    )


def build_assessment_input_from_topology_state(
    state: TopologyEditorState,
    previous: MetalJointAssessmentInput | None = None,
) -> MetalJointAssessmentInput:
    """Validate a complete draft and build the accepted topology contract.

    Unchanged layer, fastener diameter, thread minor area, temperature,
    edge-distance and net-section quantities keep the stored Quantity
    object. A changed displayed value becomes user-provided in ``mm``,
    ``mm^2``, ``mm**2``, ``deg``, ``degC`` or ``N``. An empty thread
    minor-area cell is ``None`` and is not derived. An empty edge-distance
    cell is omitted. An empty edge-normal angle clears a stored angle. An
    angle without a distance raises ``EDGE_NORMAL_WITHOUT_DISTANCE``. A
    distance for a removed layer is omitted. An empty net-section draft
    keeps surviving records. A drafted row with no geometry omits that
    record. An unchanged net-section row keeps the stored definition. A
    STRAIGHT_ROW entry that the topology edit would make invalid raises
    ``NET_SECTION_HOLES_EXCEED_WIDTH``.
    """

    _unique_required_ids(
        tuple(row.member_id for row in state.members),
        "member_id",
    )
    _unique_required_ids(
        tuple(row.layer_id for row in state.stack_layers),
        "layer_id",
    )
    plane_ids = _unique_required_ids(
        tuple(row.shear_plane_id for row in state.shear_planes),
        "shear_plane_id",
    )
    fastener_ids = _unique_required_ids(
        tuple(row.fastener_id for row in state.fasteners),
        "fastener_id",
    )
    previous_layers = (
        {} if previous is None else {item.layer_id: item for item in previous.stack_layers}
    )
    previous_fasteners = (
        {} if previous is None else {item.fastener_id: item for item in previous.fasteners}
    )
    thread_map = _thread_choice_map(state)
    expected_thread_keys = {
        (fastener_id, plane_id) for fastener_id in fastener_ids for plane_id in plane_ids
    }
    if set(thread_map) != expected_thread_keys:
        raise GuiError(
            INCOMPLETE_THREAD,
            "Every fastener and shear plane must have an explicit shank or thread choice.",
        )
    if state.design_temperature_c is not None:
        _require_finite(state.design_temperature_c, "design_temperature")

    members: list[MemberDefinition] = []
    try:
        for member_row in state.members:
            family, designation, product_form, condition, direction = _require_material_draft(
                material_family=member_row.material_family,
                material_designation=member_row.material_designation,
                product_form=member_row.product_form,
                condition=member_row.condition,
                direction=member_row.direction,
            )
            members.append(
                MemberDefinition(
                    member_id=_require_id(member_row.member_id, "member_id"),
                    material_family=family,
                    material_designation=designation,
                    product_form=product_form,
                    condition=condition,
                    direction=direction,
                )
            )
        layers: list[StackLayerDefinition] = []
        for layer_row in state.stack_layers:
            thickness_mm = _require_present_quantity(layer_row.thickness_mm, "thickness")
            previous_layer = previous_layers.get(layer_row.layer_id)
            layers.append(
                StackLayerDefinition(
                    layer_id=_require_id(layer_row.layer_id, "layer_id"),
                    member_id=_require_member_reference(layer_row.member_id),
                    thickness=keep_or_user_quantity(
                        None if previous_layer is None else previous_layer.thickness,
                        thickness_mm,
                        "mm",
                    ),
                )
            )
        planes = tuple(
            ShearPlaneDefinition(
                shear_plane_id=_require_id(plane_row.shear_plane_id, "shear_plane_id"),
                first_layer_id=_require_id(plane_row.first_layer_id, "first_layer_id"),
                second_layer_id=_require_id(plane_row.second_layer_id, "second_layer_id"),
            )
            for plane_row in state.shear_planes
        )
        fasteners: list[FastenerAssessmentDefinition] = []
        for fastener_row in state.fasteners:
            kind = _require_kind(fastener_row.kind)
            family, designation, product_form, condition, direction = _require_material_draft(
                material_family=fastener_row.material_family,
                material_designation=fastener_row.material_designation,
                product_form=fastener_row.product_form,
                condition=fastener_row.condition,
                direction=fastener_row.direction,
            )
            diameter_mm = _require_present_quantity(fastener_row.diameter_mm, "diameter")
            previous_fastener = previous_fasteners.get(fastener_row.fastener_id)
            displayed_area = fastener_row.thread_minor_area_mm2
            if displayed_area is None:
                thread_minor_area = None
            else:
                thread_minor_area = keep_or_user_quantity(
                    None if previous_fastener is None else previous_fastener.thread_minor_area,
                    _require_finite(displayed_area, "thread_minor_area"),
                    "mm^2",
                )
            edge_distances = _edge_distances_from_state(
                fastener_row.fastener_id,
                state,
                tuple(layer.layer_id for layer in layers),
                previous_fastener,
            )
            fasteners.append(
                FastenerAssessmentDefinition(
                    fastener_id=_require_id(fastener_row.fastener_id, "fastener_id"),
                    kind=kind,
                    material_family=family,
                    material_designation=designation,
                    product_form=product_form,
                    condition=condition,
                    direction=direction,
                    diameter=keep_or_user_quantity(
                        None if previous_fastener is None else previous_fastener.diameter,
                        diameter_mm,
                        "mm",
                    ),
                    shear_planes=tuple(
                        FastenerShearPlane(
                            shear_plane_id=plane.shear_plane_id,
                            thread_in_shear_plane=thread_map[
                                (fastener_row.fastener_id, plane.shear_plane_id)
                            ],
                        )
                        for plane in planes
                    ),
                    thread_minor_area=thread_minor_area,
                    edge_distances=edge_distances,
                    # Edited in their own dialog. This one must not erase them.
                    **_kept_tension_inputs(previous_fastener, kind),
                )
            )
        previous_temperature = None if previous is None else previous.design_temperature
        if state.design_temperature_c is None:
            temperature = None
        else:
            temperature = keep_or_user_quantity(
                previous_temperature,
                state.design_temperature_c,
                "degC",
            )
        net_sections = _net_sections_from_state(
            state,
            tuple(layer.layer_id for layer in layers),
            previous,
        )
        return MetalJointAssessmentInput(
            members=tuple(members),
            stack_layers=tuple(layers),
            shear_planes=planes,
            fasteners=tuple(fasteners),
            design_temperature=temperature,
            net_sections=net_sections,
            heel_axes=() if previous is None else previous.heel_axes,
            preloaded_joint=(
                DEFAULT_PRELOADED_JOINT_SETTINGS
                if previous is None
                else previous.preloaded_joint
            ),
        )
    except InvalidAssessmentError as exc:
        raise _wrap_assessment_error(exc) from exc


def displayed_load_set_id(document: ProjectDocument, load_set_id: str | None) -> str | None:
    """The requested set when it exists, else the first case, else None."""

    identifiers = load_set_ids(document)
    if load_set_id in identifiers:
        return load_set_id
    return identifiers[0] if identifiers else None


def document_for_displayed_case(
    document: ProjectDocument,
    load_set_id: str | None = None,
) -> ProjectDocument:
    """One load set as a document. A document without cases is returned as is."""

    shown_id = displayed_load_set_id(document, load_set_id)
    return document if shown_id is None else document_for_load_set(document, shown_id)


def solve_gui_job(job: GuiAnalysisJob) -> LoadSetRun:
    """Solve every load set of the frozen document. Runs on the worker thread."""

    return solve_load_sets(with_load_case(job.document))


class EditorSession:
    """In-memory editor state. Failed open/save/edit leaves every field unchanged."""

    def __init__(self, document: ProjectDocument | None = None) -> None:
        self._document = document if document is not None else make_default_si_r0_document()
        self._path: Path | None = None
        self._run: LoadSetRun | None = None
        self._envelope: JointEnvelope | None = None
        self._run_id = 0
        self._active_load_set_id: str | None = None
        self._undo: list[ProjectDocument] = []
        self._redo: list[ProjectDocument] = []
        self._saved = self._document
        self._dirty = False

    @property
    def document(self) -> ProjectDocument:
        return self._document

    @property
    def path(self) -> Path | None:
        return self._path

    @property
    def dirty(self) -> bool:
        """True after an edit. Undoing back to the saved content clears it."""

        return self._dirty

    @property
    def run(self) -> LoadSetRun | None:
        """Bundles of every load set of the current revision, or None."""

        return self._run

    @property
    def envelope(self) -> JointEnvelope | None:
        """Assessment over all load sets. None without a run or a topology."""

        return self._envelope

    @property
    def result(self) -> FrozenResultBundle | None:
        """Bundle of the active load set. None when that set has no result."""

        if self._run is None:
            return None
        shown_id = self.active_load_set_id or DEFAULT_CASE_ID
        for entry in self._run.entries:
            if entry.load_set_id == shown_id:
                return entry.bundle
        return None

    @property
    def run_id(self) -> int:
        return self._run_id

    @property
    def active_load_set_id(self) -> str | None:
        return displayed_load_set_id(self._document, self._active_load_set_id)

    def set_active_load_set(self, load_set_id: str) -> None:
        """Choose the displayed set. Not an edit: results and revision stay."""

        if load_set_id not in load_set_ids(self._document):
            raise GuiError("UNKNOWN_LOAD_SET", f"No load set has id {load_set_id!r}.")
        self._active_load_set_id = load_set_id

    @property
    def active_case(self) -> LoadCaseDefinition | None:
        """The active load case. None for a combination or without cases."""

        for case in self._document.load_cases:
            if case.case_id == self.active_load_set_id:
                return case
        return None

    @property
    def loads_editable(self) -> bool:
        """A combination derives its loads from cases, so it is read-only."""

        return not self._document.load_cases or self.active_case is not None

    def authored_forces(self) -> tuple[PlanarForceDefinition, ...]:
        """Forces of the active load set. A combination returns factored copies."""

        shown = document_for_displayed_case(self._document, self.active_load_set_id)
        return shown.analysis_input.forces

    def authored_moments(self) -> tuple[FreeMomentDefinition, ...]:
        """Free moments of the active load set."""

        shown = document_for_displayed_case(self._document, self.active_load_set_id)
        return shown.analysis_input.free_moments

    def current_request(self) -> FrozenRequest:
        return freeze_request(document_for_displayed_case(self._document))

    @property
    def can_undo(self) -> bool:
        return bool(self._undo)

    @property
    def can_redo(self) -> bool:
        return bool(self._redo)

    def undo(self) -> None:
        self._step(self._undo, self._redo)

    def redo(self) -> None:
        self._step(self._redo, self._undo)

    def _step(self, source: list[ProjectDocument], target: list[ProjectDocument]) -> None:
        if not source:
            return
        target.append(self._document)
        # The counter still rises, so a run of the left state cannot be accepted.
        self._document = replace(
            source.pop(), input_revision=self._document.input_revision + 1
        )
        # The revision counter is not content.
        self._dirty = self._document != replace(
            self._saved, input_revision=self._document.input_revision
        )
        self._drop_results()

    def apply_document(self, document: ProjectDocument) -> None:
        """Store an edited document as one revision and one undo step."""

        if document == self._document:
            return
        self._store(replace(document, input_revision=self._document.input_revision + 1))

    def _store(self, document: ProjectDocument) -> None:
        self._undo.append(self._document)
        del self._undo[:-_UNDO_LIMIT]
        self._redo.clear()
        self._document = document
        self._dirty = True
        self._drop_results()

    def _drop_results(self) -> None:
        self._run = None
        self._envelope = None

    def _adopt(self, document: ProjectDocument, path: Path | None) -> None:
        """Start on another document. Undo must not reach into the previous one."""

        self._document = document
        self._saved = document
        self._dirty = False
        self._path = path
        self._active_load_set_id = None
        self._undo.clear()
        self._redo.clear()
        self._drop_results()

    def new_document(self) -> None:
        """Replace the session with the deterministic untitled SI R0 document."""

        self._adopt(make_default_si_r0_document(), None)

    def open_path(self, path: Path | str) -> None:
        """Load and validate a ``.nytx`` file. The source file is not written."""

        target = Path(path)
        document = load_nytx(target)
        validate_document(document)
        self._adopt(document, target)

    def open_example(self, name: str) -> None:
        """Start a new project from a packaged example. It has no path yet."""

        document = load_example(name)
        validate_document(document)
        self._adopt(document, None)

    def save_path(self, path: Path | str) -> None:
        """Atomically write the current document. Dirty/path update only after success."""

        target = Path(path)
        save_nytx(self._document, target)
        self._path = target
        self._saved = self._document
        self._dirty = False

    def set_project_id(self, project_id: str) -> None:
        cleaned = _require_non_empty_text(project_id, "project_id")
        if cleaned == self._document.project.project_id:
            return
        self._commit_new_revision(project=replace(self._document.project, project_id=cleaned))

    def set_project_name(self, name: str) -> None:
        cleaned = _require_non_empty_text(name, "name")
        if cleaned == self._document.project.name:
            return
        self._commit_new_revision(project=replace(self._document.project, name=cleaned))

    def set_analysis_method(self, method_id: str, method_revision: str) -> None:
        """Assign an authorable R0 or R1 identity. Legacy cannot be newly selected."""

        current = (
            self._document.analysis_settings.method_id,
            self._document.analysis_settings.method_revision,
        )
        requested = (method_id, method_revision)
        if requested == current:
            return
        if requested not in AUTHORABLE_METHOD_IDENTITIES:
            raise GuiError(
                UNSUPPORTED_METHOD,
                (
                    f"Method {method_id!r} revision {method_revision!r} cannot be "
                    "assigned by the author."
                ),
            )
        if requested == (R1_METHOD_ID, R1_METHOD_REVISION):
            _require_positive_physical_stiffnesses(self._document.analysis_input.fasteners)
        self._commit_new_revision(
            analysis_settings=AnalysisSettings(
                method_id=method_id,
                method_revision=method_revision,
            )
        )

    def replace_fasteners(self, rows: Sequence[FastenerRow]) -> None:
        fasteners = self._build_fasteners(rows)
        if fasteners == self._document.analysis_input.fasteners:
            return
        kept_ids = {item.fastener_id for item in fasteners}
        # A tension belongs to its fastener and leaves with it.
        cases = tuple(
            replace(
                case,
                fastener_tensions=tuple(
                    item for item in case.fastener_tensions if item.fastener_id in kept_ids
                ),
            )
            for case in self._document.load_cases
        )
        self._commit_new_revision(
            analysis_input=replace(self._document.analysis_input, fasteners=fasteners),
            load_cases=cases,
        )

    def replace_forces(self, rows: Sequence[ForceRow]) -> None:
        forces = self._build_forces(rows)
        self._commit_authored_loads(forces=forces, moments=self.authored_moments())

    def replace_moments(self, rows: Sequence[MomentRow]) -> None:
        moments = self._build_moments(rows)
        self._commit_authored_loads(forces=self.authored_forces(), moments=moments)

    def replace_assessment_topology(self, state: TopologyEditorState) -> None:
        """Replace authored topology atomically. Domain-equal drafts are a no-op."""

        current_ids = tuple(
            item.fastener_id for item in self._document.analysis_input.fasteners
        )
        draft_ids = tuple(row.fastener_id for row in state.fasteners)
        if draft_ids != current_ids:
            raise GuiError(
                FASTENER_ID_MISMATCH,
                "Assessment fastener IDs must match the current distribution group "
                "in authored order.",
            )
        built = build_assessment_input_from_topology_state(
            state,
            self._document.assessment_input,
        )
        if built == self._document.assessment_input:
            return
        self._commit_new_revision(assessment_input=built, replace_assessment=True)

    def clear_assessment_topology(self) -> None:
        """Remove authored topology. Clearing absent topology is a no-op."""

        if self._document.assessment_input is None:
            return
        self._commit_new_revision(assessment_input=None, replace_assessment=True)

    def set_assessment_settings(
        self,
        mode: AllowableBasisMode,
        basis: StatisticalBasis | None,
    ) -> None:
        """Store the basis policy. Equal settings do not open a new revision."""

        current = self._document.assessment_settings
        try:
            settings = AssessmentSettings(
                mode,
                basis,
                current.check_set,
                current.shear_out_length_rule,
            )
        except DomainError as exc:
            raise GuiError(exc.code, str(exc)) from exc
        if settings == current:
            return
        self._commit_new_revision(assessment_settings=settings)

    def set_check_set(self, check_set: AssessmentCheckSet) -> None:
        """Store another check set. Mode and basis stay. An equal set is a no-op."""

        current = self._document.assessment_settings
        if check_set == current.check_set:
            return
        try:
            settings = AssessmentSettings(
                current.allowable_basis_mode,
                current.required_statistical_basis,
                check_set,
                current.shear_out_length_rule,
            )
        except DomainError as exc:
            raise GuiError(exc.code, str(exc)) from exc
        if settings == current:
            return
        self._commit_new_revision(assessment_settings=settings)

    def set_assessment_policy(
        self,
        mode: AllowableBasisMode,
        basis: StatisticalBasis | None,
        check_set: AssessmentCheckSet,
        *,
        shear_out_length_rule: ShearOutLengthRule | None = None,
    ) -> None:
        """Store mode, basis, check set and the length rule as one revision.

        ``shear_out_length_rule is None`` keeps the stored rule. An equal
        policy does not open a new revision, so repeating the same rule
        with the same mode, basis and check set is a no-op.
        """

        current = self._document.assessment_settings
        rule = (
            current.shear_out_length_rule
            if shear_out_length_rule is None
            else shear_out_length_rule
        )
        try:
            settings = AssessmentSettings(
                mode,
                basis,
                check_set,
                rule,
            )
        except DomainError as exc:
            raise GuiError(exc.code, str(exc)) from exc
        if settings == current:
            return
        self._commit_new_revision(assessment_settings=settings)

    def set_shear_out_length_rule(self, rule: ShearOutLengthRule) -> None:
        """Store the shear-out length rule. An equal value is a no-op."""

        current = self._document.assessment_settings
        if rule == current.shear_out_length_rule:
            return
        try:
            settings = AssessmentSettings(
                current.allowable_basis_mode,
                current.required_statistical_basis,
                current.check_set,
                rule,
            )
        except DomainError as exc:
            raise GuiError(exc.code, str(exc)) from exc
        if settings == current:
            return
        self._commit_new_revision(assessment_settings=settings)

    def embed_allowable_library(self, path: Path | str, snapshot_id: str) -> None:
        """Load one verified library and embed it. The library file is not written.

        ``embed_allowable_snapshot`` already increments ``input_revision`` by
        one. This method keeps that revision and does not increment again.
        """

        try:
            snapshot = load_allowable_library(Path(path), snapshot_id=snapshot_id)
            document = embed_allowable_snapshot(self._document, snapshot)
        except (NytxError, DomainError) as exc:
            raise GuiError(exc.code, str(exc)) from exc
        self._adopt_prepared_revision(document)

    def remove_embedded_snapshot(self, snapshot_id: str) -> None:
        """Drop one embedded snapshot. An unknown id does not edit the session."""

        snapshots = self._document.embedded_library_snapshots
        kept = tuple(item for item in snapshots if item.snapshot_id != snapshot_id)
        if len(kept) == len(snapshots):
            raise GuiError(
                "UNKNOWN_SNAPSHOT_ID",
                f"No embedded snapshot has snapshot_id {snapshot_id!r}.",
            )
        self._commit_new_revision(embedded_library_snapshots=kept)

    def prepare_run(self) -> GuiAnalysisJob:
        """Freeze the document and allocate the next in-memory ``run_id``.

        The flat identity fields belong to the first load set. ``document``
        is the complete frozen input of the run.
        """

        request = freeze_request(document_for_displayed_case(self._document))
        self._run_id += 1
        return GuiAnalysisJob(
            run_id=self._run_id,
            project_id=request.project_id,
            input_revision=request.input_revision,
            input_hash=request.input_hash,
            method_id=request.method_id,
            method_revision=request.method_revision,
            request=request,
            document=self._document,
        )

    def accept_run(self, job: GuiAnalysisJob, run: LoadSetRun) -> FrozenResultBundle | None:
        """Store ``run`` only when the document is still the one that was solved."""

        current = freeze_request(document_for_displayed_case(self._document))
        if not self._job_matches_current(job, current) or job.document != self._document:
            raise StaleGuiResultError()
        solved = with_load_case(self._document)
        if tuple(item.load_set_id for item in run.entries) != load_set_ids(solved):
            raise StaleGuiResultError()
        try:
            envelope = (
                None if solved.assessment_input is None else assess_load_sets(solved, run)
            )
        except ResultIdentityError as exc:
            raise StaleGuiResultError() from exc
        self._run = run
        self._envelope = envelope
        return self.result

    def _job_matches_current(self, job: GuiAnalysisJob, current: FrozenRequest) -> bool:
        return (
            job.run_id == self._run_id
            and job.project_id == current.project_id
            and job.input_revision == current.input_revision
            and job.input_hash == current.input_hash
            and job.method_id == current.method_id
            and job.method_revision == current.method_revision
            and job.request == current
        )

    def _commit_new_revision(
        self,
        *,
        project: Project | None = None,
        analysis_input: RigidPlanarDefinition | None = None,
        analysis_settings: AnalysisSettings | None = None,
        assessment_input: MetalJointAssessmentInput | None = None,
        replace_assessment: bool = False,
        assessment_settings: AssessmentSettings | None = None,
        embedded_library_snapshots: tuple[EmbeddedAllowableSnapshot, ...] | None = None,
        load_cases: tuple[LoadCaseDefinition, ...] | None = None,
    ) -> None:
        cases = self._document.load_cases if load_cases is None else load_cases
        if replace_assessment:
            cases = _cases_for_layers(cases, assessment_input)
        document = replace(
            self._document,
            input_revision=self._document.input_revision + 1,
            project=self._document.project if project is None else project,
            analysis_input=(
                self._document.analysis_input if analysis_input is None else analysis_input
            ),
            analysis_settings=(
                self._document.analysis_settings if analysis_settings is None else analysis_settings
            ),
            assessment_input=(
                assessment_input if replace_assessment else self._document.assessment_input
            ),
            # In the same step: a case may not name a removed fastener or layer.
            load_cases=cases,
        )
        if assessment_settings is not None:
            document = replace(document, assessment_settings=assessment_settings)
        if embedded_library_snapshots is not None:
            document = replace(document, embedded_library_snapshots=embedded_library_snapshots)
        self._store(document)

    def _adopt_prepared_revision(self, document: ProjectDocument) -> None:
        """Store a document whose ``input_revision`` was already increased by one.

        ``embed_allowable_snapshot`` owns that increment. Passing the same
        document through ``_commit_new_revision`` would count the edit twice.
        """

        self._store(document)

    def _build_fasteners(
        self, rows: Sequence[FastenerRow]
    ) -> tuple[RigidPlanarFastenerDefinition, ...]:
        if len(rows) == 0:
            raise GuiError(
                EMPTY_FASTENER_GROUP,
                "A fastener group must contain at least one fastener.",
            )
        identifiers = [_require_id(row.fastener_id, "fastener_id") for row in rows]
        if len(identifiers) != len(set(identifiers)):
            raise GuiError(DUPLICATE_ID, "Fastener IDs must be unique.")
        existing = {item.fastener_id: item for item in self._document.analysis_input.fasteners}
        built: list[RigidPlanarFastenerDefinition] = []
        for row, fastener_id in zip(rows, identifiers, strict=True):
            previous = existing.get(fastener_id)
            x_mm = _require_finite(row.x_mm, "x")
            y_mm = _require_finite(row.y_mm, "y")
            weight = _require_positive_weight(row.weight, "weight")
            built.append(
                RigidPlanarFastenerDefinition(
                    fastener_id=fastener_id,
                    x=keep_or_user_quantity(None if previous is None else previous.x, x_mm, "mm"),
                    y=keep_or_user_quantity(None if previous is None else previous.y, y_mm, "mm"),
                    relative_weight=keep_or_user_quantity(
                        None if previous is None else previous.relative_weight,
                        weight,
                        "dimensionless",
                    ),
                    scalar_stiffness=_build_scalar_stiffness(
                        None if previous is None else previous.scalar_stiffness,
                        row.scalar_stiffness_n_per_mm,
                        required=_is_r1_identity(self._document.analysis_settings),
                    ),
                )
            )
        return tuple(built)

    def _commit_authored_loads(
        self,
        *,
        forces: tuple[PlanarForceDefinition, ...],
        moments: tuple[FreeMomentDefinition, ...],
    ) -> None:
        """Store one force/moment edit on the active case.

        The first real edit of a document without cases creates ``LC1`` and
        moves both collections out of ``analysis_input``. Later edits replace
        only the active case. An edit that rebuilds the same tuples does not
        open a revision.
        """

        if forces == self.authored_forces() and moments == self.authored_moments():
            return
        if not self.loads_editable:
            raise GuiError(
                COMBINATION_LOADS_READ_ONLY,
                "A combination takes its loads from load cases.",
            )
        cases = with_load_case(self._document).load_cases
        active_id = self.active_load_set_id or DEFAULT_CASE_ID
        self._commit_new_revision(
            analysis_input=replace(
                self._document.analysis_input, forces=(), free_moments=()
            ),
            load_cases=tuple(
                replace(case, forces=forces, free_moments=moments)
                if case.case_id == active_id
                else case
                for case in cases
            ),
        )

    def _build_forces(self, rows: Sequence[ForceRow]) -> tuple[PlanarForceDefinition, ...]:
        identifiers = [_require_id(row.load_id, "load_id") for row in rows]
        moment_ids = [item.load_id for item in self.authored_moments()]
        self._require_unique_load_ids(identifiers, moment_ids)
        existing = {item.load_id: item for item in self.authored_forces()}
        built: list[PlanarForceDefinition] = []
        for row, load_id in zip(rows, identifiers, strict=True):
            previous = existing.get(load_id)
            fx_n = _require_finite(row.fx_n, "fx")
            fy_n = _require_finite(row.fy_n, "fy")
            x_mm = _require_finite(row.x_mm, "x")
            y_mm = _require_finite(row.y_mm, "y")
            built.append(
                PlanarForceDefinition(
                    load_id=load_id,
                    fx=keep_or_user_quantity(None if previous is None else previous.fx, fx_n, "N"),
                    fy=keep_or_user_quantity(None if previous is None else previous.fy, fy_n, "N"),
                    x=keep_or_user_quantity(None if previous is None else previous.x, x_mm, "mm"),
                    y=keep_or_user_quantity(None if previous is None else previous.y, y_mm, "mm"),
                )
            )
        return tuple(built)

    def _build_moments(self, rows: Sequence[MomentRow]) -> tuple[FreeMomentDefinition, ...]:
        identifiers = [_require_id(row.load_id, "load_id") for row in rows]
        force_ids = [item.load_id for item in self.authored_forces()]
        self._require_unique_load_ids(identifiers, force_ids)
        existing = {item.load_id: item for item in self.authored_moments()}
        built: list[FreeMomentDefinition] = []
        for row, load_id in zip(rows, identifiers, strict=True):
            previous = existing.get(load_id)
            mz_n_mm = _require_finite(row.mz_n_mm, "mz")
            built.append(
                FreeMomentDefinition(
                    load_id=load_id,
                    mz=keep_or_user_quantity(
                        None if previous is None else previous.mz, mz_n_mm, "N*mm"
                    ),
                )
            )
        return tuple(built)

    def _require_unique_load_ids(
        self, incoming: Sequence[str], other_existing: Sequence[str]
    ) -> None:
        if len(incoming) != len(set(incoming)):
            raise GuiError(DUPLICATE_ID, "Load IDs must be unique.")
        overlap = set(incoming) & set(other_existing)
        if overlap:
            raise GuiError(
                DUPLICATE_ID,
                "Load IDs must be unique across forces and free moments.",
            )
