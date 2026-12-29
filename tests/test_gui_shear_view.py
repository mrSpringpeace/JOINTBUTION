"""Qt-free projection of the fastener shear assessment.

Numbers are the core results. This module does not recompute Eq. 12 or Eq. 13.
"""

from __future__ import annotations

from dataclasses import replace

from jointbution.core import (
    R0_METHOD_ID,
    R0_METHOD_REVISION,
    AllowableApplicability,
    AllowableBasis,
    AllowableBasisMode,
    AllowableDefinition,
    AllowableProperty,
    AnalysisSettings,
    AssessmentCheckSet,
    AssessmentCompleteness,
    AssessmentEvaluation,
    AssessmentSettings,
    AssessmentSource,
    EmbeddedAllowableSnapshot,
    FastenerAssessmentDefinition,
    FastenerKind,
    FastenerShearPlane,
    JointConfiguration,
    MaterialFamily,
    MemberDefinition,
    MetalJointAssessmentInput,
    PlanarForceDefinition,
    Project,
    ProjectDocument,
    Provenance,
    Quantity,
    QuantityRange,
    RigidPlanarDefinition,
    RigidPlanarFastenerDefinition,
    ShearPlaneDefinition,
    StackLayerDefinition,
    UnitSystem,
)
from jointbution.gui.presenter import (
    SHEAR_VIEW_ASSESSED,
    SHEAR_VIEW_ERROR,
    SHEAR_VIEW_NO_RESULT,
    SHEAR_VIEW_NO_TOPOLOGY,
    fastener_shear_view,
)
from jointbution.orchestration import assess_fastener_shear_bundle, solve_bundle

_ALLOWABLE_N = 6242.972921213637
_DIAMETER_MM = 4.8
_FSU_MPA = 345.0
_THREAD_AREA_MM2 = 14.2


def _quantity(value: float, unit: str) -> Quantity:
    return Quantity(
        value=value,
        unit=unit,
        provenance=Provenance.USER_PROVIDED,
        confidence=1.0,
        source="synthetic shear",
    )


def _member(member_id: str, designation: str) -> MemberDefinition:
    return MemberDefinition(
        member_id=member_id,
        material_family=MaterialFamily.ALUMINIUM_ALLOY,
        material_designation=designation,
        product_form="sheet",
        condition="synthetic-T",
        direction="L",
    )


def _snapshot(kind: FastenerKind) -> EmbeddedAllowableSnapshot:
    claim = AllowableDefinition(
        allowable_id="fsu-f1",
        property=AllowableProperty.FSU,
        basis=AllowableBasis.ULTIMATE,
        value=_quantity(_FSU_MPA, "MPa"),
        applicability=AllowableApplicability(
            material_family=MaterialFamily.STEEL,
            fastener_kind=kind,
            material_designation="synthetic-fastener-steel",
            product_form="bar",
            condition="synthetic-HT",
            direction="L",
            thickness_range=None,
            diameter_range=None,
            edge_distance_ratio=None,
            temperature_range=QuantityRange(
                _quantity(219.15, "K"),
                _quantity(366.15, "K"),
            ),
            statistical_basis=None,
            joint_configuration=None,
        ),
        source=AssessmentSource(
            source_id="synthetic-shear-source",
            title="Synthetic controlled fastener shear allowable",
            revision="test",
            locator="contract test only; not a public table",
            public_url=None,
            scope="Shear-check identity only; not a production allowable.",
            limitations=("No numerical production table is stored.",),
        ),
    )
    return EmbeddedAllowableSnapshot(
        snapshot_id="snap-shear",
        library_id="synthetic-controlled-library",
        library_revision="r1",
        allowables=(claim,),
    )


def _assessment(
    *,
    assessment: str,
    fastener_id: str,
    threads: tuple[bool, ...],
    thread_minor_area_mm2: float | None,
    fastener_kind: FastenerKind,
) -> MetalJointAssessmentInput:
    if assessment == "single":
        members = (
            _member("M1", "synthetic-alloy-A"),
            _member("M2", "synthetic-alloy-B"),
        )
        layers = (
            StackLayerDefinition("L1", "M1", _quantity(1.6, "mm")),
            StackLayerDefinition("L2", "M2", _quantity(2.0, "mm")),
        )
        planes = (ShearPlaneDefinition("P1", "L1", "L2"),)
    else:
        members = (
            _member("M1", "synthetic-alloy-A"),
            _member("M2", "synthetic-alloy-B"),
            _member("M3", "synthetic-alloy-A"),
        )
        layers = (
            StackLayerDefinition("L1", "M1", _quantity(1.6, "mm")),
            StackLayerDefinition("L2", "M2", _quantity(2.0, "mm")),
            StackLayerDefinition("L3", "M3", _quantity(1.6, "mm")),
        )
        planes = (
            ShearPlaneDefinition("P1", "L1", "L2"),
            ShearPlaneDefinition("P2", "L2", "L3"),
        )
    area = None
    if thread_minor_area_mm2 is not None:
        area = _quantity(thread_minor_area_mm2, "mm**2")
    fastener = FastenerAssessmentDefinition(
        fastener_id=fastener_id,
        kind=fastener_kind,
        material_family=MaterialFamily.STEEL,
        material_designation="synthetic-fastener-steel",
        product_form="bar",
        condition="synthetic-HT",
        direction="L",
        diameter=_quantity(_DIAMETER_MM, "mm"),
        shear_planes=tuple(
            FastenerShearPlane(plane.shear_plane_id, flag)
            for plane, flag in zip(planes, threads, strict=True)
        ),
        thread_minor_area=area,
    )
    return MetalJointAssessmentInput(
        members=members,
        stack_layers=layers,
        shear_planes=planes,
        fasteners=(fastener,),
        design_temperature=_quantity(296.15, "K"),
    )


def synthetic_shear_document(
    *,
    force_n: float = 10000.0,
    assessment: str = "single",
    with_fsu: bool = True,
    analysis_fastener_id: str = "F1",
    assessment_fastener_id: str = "F1",
    threads: tuple[bool, ...] | None = None,
    thread_minor_area_mm2: float | None = None,
    fastener_kind: FastenerKind = FastenerKind.BOLT,
) -> ProjectDocument:
    """Synthetic R0 joint. ``assessment`` is ``none``, ``single`` or ``double``."""

    if assessment not in {"none", "single", "double"}:
        raise ValueError(f"Unknown assessment layout {assessment!r}.")
    plane_count = {"none": 0, "single": 1, "double": 2}[assessment]
    if threads is None:
        threads = tuple(False for _ in range(plane_count))
    if len(threads) != plane_count:
        raise ValueError("threads must name every shear plane of the layout.")
    assessment_input = None
    snapshots: tuple[EmbeddedAllowableSnapshot, ...] = ()
    if assessment != "none":
        assessment_input = _assessment(
            assessment=assessment,
            fastener_id=assessment_fastener_id,
            threads=threads,
            thread_minor_area_mm2=thread_minor_area_mm2,
            fastener_kind=fastener_kind,
        )
        if with_fsu:
            snapshots = (_snapshot(fastener_kind),)
    return ProjectDocument(
        project=Project(
            project_id="synthetic-shear-0001",
            name="Synthetic shear joint",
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
            fasteners=(
                RigidPlanarFastenerDefinition(
                    fastener_id=analysis_fastener_id,
                    x=_quantity(0.0, "mm"),
                    y=_quantity(0.0, "mm"),
                    relative_weight=_quantity(1.0, "dimensionless"),
                ),
            ),
            forces=(
                PlanarForceDefinition(
                    load_id="L1",
                    fx=_quantity(force_n, "N"),
                    fy=_quantity(0.0, "N"),
                    x=_quantity(0.0, "mm"),
                    y=_quantity(0.0, "mm"),
                ),
            ),
        ),
        assessment_settings=AssessmentSettings(
            AllowableBasisMode.SINGLE_VALUE,
            None,
            AssessmentCheckSet.PUBLIC_NASA_MIL,
        ),
        assessment_input=assessment_input,
        embedded_library_snapshots=snapshots,
    )


def test_view_kinds_cover_missing_result_topology_mismatch_and_assessment() -> None:
    assessed_document = synthetic_shear_document()
    assert fastener_shear_view(assessed_document, None).kind == SHEAR_VIEW_NO_RESULT
    bare = synthetic_shear_document(assessment="none")
    assert fastener_shear_view(bare, None).kind == SHEAR_VIEW_NO_RESULT

    bare_view = fastener_shear_view(bare, solve_bundle(bare))
    assert bare_view.kind == SHEAR_VIEW_NO_TOPOLOGY
    assert bare_view.rows == ()
    assert bare_view.completeness is None
    assert bare_view.verdict is None
    assert bare_view.error_code is None

    mismatched = synthetic_shear_document(assessment_fastener_id="F9")
    mismatched_view = fastener_shear_view(mismatched, solve_bundle(mismatched))
    assert mismatched_view.kind == SHEAR_VIEW_ERROR
    assert mismatched_view.error_code == "FASTENER_LOAD_MISMATCH"
    assert mismatched_view.rows == ()
    assert mismatched_view.completeness is None
    assert mismatched_view.verdict is None

    bundle = solve_bundle(assessed_document)
    view = fastener_shear_view(assessed_document, bundle)
    direct = assess_fastener_shear_bundle(assessed_document, bundle)
    assert view.kind == SHEAR_VIEW_ASSESSED
    assert view.completeness is direct.summary.completeness
    assert view.verdict is direct.summary.verdict
    assert view.error_code is None
    assert len(view.rows) == sum(len(item.planes) for item in direct.results)


def test_stale_bundle_is_an_error_without_rows() -> None:
    document = synthetic_shear_document()
    bundle = solve_bundle(document)
    edited = replace(document, input_revision=document.input_revision + 1)
    view = fastener_shear_view(edited, bundle)
    assert view.kind == SHEAR_VIEW_ERROR
    assert view.error_code == "STALE_RESULT"
    assert view.rows == ()
    assert view.completeness is None
    assert view.verdict is None


def test_single_shear_numbers_are_copied_and_double_shear_splits_the_resultant() -> None:
    document = synthetic_shear_document()
    bundle = solve_bundle(document)
    view = fastener_shear_view(document, bundle)
    direct = assess_fastener_shear_bundle(document, bundle)
    plane = direct.results[0].planes[0]
    assert plane.allowable_load is not None
    row = view.rows[0]
    assert row.allowable_load_n == _ALLOWABLE_N
    assert row.allowable_load_n == plane.allowable_load.convert_to("N").value
    assert row.reserve_factor == plane.reserve_factor
    assert row.reserve_factor == direct.results[0].governing_reserve_factor
    assert row.plane_load_n == bundle.run.result.fasteners[0].magnitude_n

    double_document = synthetic_shear_document(assessment="double")
    double_bundle = solve_bundle(double_document)
    double_view = fastener_shear_view(double_document, double_bundle)
    resultant = double_bundle.run.result.fasteners[0].magnitude_n
    assert len(double_view.rows) == 2
    assert resultant == 10000.0
    for item in double_view.rows:
        assert item.plane_load_n == 5000.0
        assert item.plane_load_n == resultant / 2.0


def test_missing_fsu_stays_unevaluated_with_the_plane_load() -> None:
    document = synthetic_shear_document(with_fsu=False)
    bundle = solve_bundle(document)
    view = fastener_shear_view(document, bundle)
    direct = assess_fastener_shear_bundle(document, bundle)
    core_plane = direct.results[0].planes[0]
    assert core_plane.plane_load is not None
    row = view.rows[0]
    assert view.kind == SHEAR_VIEW_ASSESSED
    assert view.completeness is AssessmentCompleteness.INCOMPLETE
    assert view.completeness is direct.summary.completeness
    assert row.evaluation is AssessmentEvaluation.NOT_EVALUATED
    assert row.missing_inputs == ("fsu_allowable:no_match",)
    assert row.allowable_load_n is None
    assert row.reserve_factor is None
    assert row.plane_load_n == core_plane.plane_load.convert_to("N").value
    assert row.governing is False


def test_threaded_plane_is_the_only_governing_plane() -> None:
    document = synthetic_shear_document(
        assessment="double",
        threads=(False, True),
        thread_minor_area_mm2=_THREAD_AREA_MM2,
    )
    bundle = solve_bundle(document)
    view = fastener_shear_view(document, bundle)
    direct = assess_fastener_shear_bundle(document, bundle)
    assert [row.shear_plane_id for row in view.rows] == ["P1", "P2"]
    assert [row.governing for row in view.rows] == [False, True]
    assert view.rows[0].thread_in_shear_plane is False
    assert view.rows[1].thread_in_shear_plane is True
    assert view.rows[1].shear_plane_id == direct.results[0].governing_shear_plane_id
    assert view.rows[1].configuration is JointConfiguration.SYMMETRIC_DOUBLE_SHEAR


def test_zero_load_and_rivet_warnings_are_copied() -> None:
    zero_document = synthetic_shear_document(force_n=0.0)
    zero_view = fastener_shear_view(zero_document, solve_bundle(zero_document))
    assert zero_view.rows[0].warnings == ("ZERO_SHEAR_LOAD",)
    assert zero_view.rows[0].reserve_factor is None
    assert zero_view.rows[0].plane_load_n == 0.0
    assert zero_view.rows[0].allowable_load_n == _ALLOWABLE_N

    rivet_document = synthetic_shear_document(
        fastener_kind=FastenerKind.RIVET,
        force_n=1000.0,
    )
    rivet_view = fastener_shear_view(rivet_document, solve_bundle(rivet_document))
    assert rivet_view.rows[0].warnings == ("RIVET_OWNER_CLASSIC_METHOD",)
