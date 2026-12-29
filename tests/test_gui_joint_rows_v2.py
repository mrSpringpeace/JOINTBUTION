"""Joint rows follow the summary order and copy shear-out and net-section numbers."""

from __future__ import annotations

import os
from dataclasses import replace
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QTableWidget

from jointbution.core import (
    R0_METHOD_ID,
    R0_METHOD_REVISION,
    AllowableBasisMode,
    AllowableMatchStatus,
    AnalysisSettings,
    AssessmentApplicability,
    AssessmentCheckKind,
    AssessmentCheckSet,
    AssessmentEvaluation,
    AssessmentSettings,
    FastenerEdgeDistance,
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
    UnitSystem,
)
from jointbution.core.assessment import edge_shear_out as edge_shear_out_module
from jointbution.core.assessment import net_section as net_section_module
from jointbution.gui.presenter import joint_assessment_view
from jointbution.i18n import load_catalogs, translate
from jointbution.io.project_json import save_nytx
from jointbution.orchestration import assess_joint_bundle, solve_bundle
from test_gui_joint_panel import _cell, _close, _settle, _window
from test_gui_shear_view import synthetic_shear_document
from test_net_section import _HOLES_MM, _handbook, _quantity, _snapshot

# Inline missing-input tokens. ``ftu:matched`` is not one of them: a matched
# Ftu lets shear-out estimate Fsu. ``ZERO_SHEAR_LOAD`` is a warning constant
# in the edge shear-out module; the task list did not name it.
_MISSING_TOKENS = (
    "edge_distance",
    "fastener_force_direction",
    "net_section_geometry",
    "fastener_positions",
    "net_section_mixed_diameters",
    "net_section_no_ligament",
    "net_section_hole_fraction",
    "kr_outside_ecss_curve",
)
_FORBIDDEN_EMPTY_RF = ("0", "inf", "∞")


def _user_mm(value: float) -> Quantity:
    return Quantity(
        value=value,
        unit="mm",
        provenance=Provenance.USER_PROVIDED,
        confidence=1.0,
        source="synthetic edge",
    )


def _with_far_edge(document: ProjectDocument) -> ProjectDocument:
    """e = 10 mm and D = 4.8 mm, so e/D is at least 2 on layer L1."""

    assessment = document.assessment_input
    assert assessment is not None
    fastener = assessment.fasteners[0]
    edge = FastenerEdgeDistance("L1", _user_mm(10.0))
    updated = replace(
        fastener, edge_distances=(edge,), hole_diameter=fastener.diameter
    )
    return replace(
        document,
        assessment_input=replace(assessment, fasteners=(updated,)),
    )


def _handbook_document() -> ProjectDocument:
    """§9.5.2-like joint. Positions are the analysis coordinates the bundle publishes."""

    joint, _loads, claims = _handbook()
    fasteners = tuple(
        RigidPlanarFastenerDefinition(
            fastener_id=fastener_id,
            x=_quantity(x_mm, "mm"),
            y=_quantity(y_mm, "mm"),
            relative_weight=_quantity(1.0, "dimensionless"),
        )
        for fastener_id, x_mm, y_mm in _HOLES_MM
    )
    return ProjectDocument(
        project=Project(
            project_id="synthetic-net-section-0001",
            name="Synthetic net-section joint",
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
                    load_id="P",
                    fx=_quantity(1000.0, "N"),
                    fy=_quantity(0.0, "N"),
                    x=_quantity(20.0, "mm"),
                    y=_quantity(30.0, "mm"),
                ),
            ),
        ),
        assessment_settings=AssessmentSettings(
            AllowableBasisMode.SINGLE_VALUE,
            None,
            AssessmentCheckSet.PUBLIC_NASA_MIL,
        ),
        assessment_input=joint,
        embedded_library_snapshots=_snapshot(*claims),
    )


def test_single_plane_rows_match_required_check_ids_in_order() -> None:
    """One plane keeps one shear row per check id.

    A double-shear fastener publishes two plane rows that share one
    fastener-shear check id. This equality is the single-plane layout.
    """

    document = synthetic_shear_document()
    bundle = solve_bundle(document)
    view = joint_assessment_view(document, bundle)
    direct = assess_joint_bundle(document, bundle, None)
    assert [row.check_id for row in view.rows] == list(direct.summary.required_check_ids)
    assert any(row.kind is AssessmentCheckKind.EDGE_SHEAR_OUT for row in view.rows)
    assert any(row.kind is AssessmentCheckKind.NET_SECTION_TENSION for row in view.rows)


def test_not_applicable_shear_out_has_empty_numbers_and_localized_status() -> None:
    document = _with_far_edge(synthetic_shear_document())
    bundle = solve_bundle(document)
    view = joint_assessment_view(document, bundle)
    row = next(
        item
        for item in view.rows
        if item.kind is AssessmentCheckKind.EDGE_SHEAR_OUT and item.subject == "F1 / L1"
    )
    assert row.applicability is AssessmentApplicability.NOT_APPLICABLE
    assert row.evaluation is AssessmentEvaluation.NOT_EVALUATED
    assert row.demand_n is None
    assert row.capacity_n is None
    assert row.reserve_factor is None
    assert row.method_id is None
    basis = dict(row.details)["applicability_basis"]
    assert basis == edge_shear_out_module._NOT_APPLICABLE_BASIS
    assert translate("en", "gui.shear.applicability.not_applicable") == "Not applicable"
    assert translate("cs", "gui.shear.applicability.not_applicable") == "Nepoužitelné"


def test_handbook_net_section_capacity_is_the_core_value() -> None:
    document = _handbook_document()
    bundle = solve_bundle(document)
    view = joint_assessment_view(document, bundle)
    direct = assess_joint_bundle(document, bundle, None)
    core = next(item for item in direct.net_section if item.layer_id == "L1")
    row = next(
        item
        for item in view.rows
        if item.kind is AssessmentCheckKind.NET_SECTION_TENSION and item.subject == "L1"
    )
    assert core.allowable_load is not None
    capacity_n = core.allowable_load.convert_to("N").value
    assert row.capacity_n == capacity_n
    assert row.capacity_n == 0.9 * 427.0 * 1109.0
    assert core.geometry is NetSectionGeometry.STAGGERED_PATHS
    assert dict(row.details)["geometry"] == NetSectionGeometry.STAGGERED_PATHS.value
    assert dict(row.details)["reduction_source"] == NetSectionReductionSource.AUTHORED.value
    assert dict(row.details)["tension_source"] == NetSectionTensionSource.AUTHORED.value


def test_every_shear_out_and_net_section_token_has_en_and_cs_text() -> None:
    catalogs = load_catalogs()
    edge_source = Path(edge_shear_out_module.__file__).read_text(encoding="utf-8")
    net_source = Path(net_section_module.__file__).read_text(encoding="utf-8")
    keys: set[str] = set()
    for enum_type, prefix in (
        (ShearOutLengthRule, "gui.enum.shear_out_length_rule."),
        (NetSectionGeometry, "gui.enum.net_section_geometry."),
        (NetSectionTensionSource, "gui.enum.net_section_tension_source."),
        (NetSectionReductionSource, "gui.enum.net_section_reduction_source."),
    ):
        for item in enum_type:
            keys.add(f"{prefix}{item.value}")
    for kind in (
        AssessmentCheckKind.EDGE_SHEAR_OUT,
        AssessmentCheckKind.NET_SECTION_TENSION,
    ):
        keys.add(f"gui.joint.kind.{kind.value}")
    for token in _MISSING_TOKENS:
        assert f'"{token}"' in edge_source or f'"{token}"' in net_source
        keys.add(f"gui.joint.missing.{token}")
    for status in AllowableMatchStatus:
        if status is AllowableMatchStatus.MATCHED:
            continue
        keys.add(f"gui.joint.missing.fsu.{status.value}")
        keys.add(f"gui.joint.missing.ftu.{status.value}")
    for warning in (
        edge_shear_out_module._FULL_FORCE,
        edge_shear_out_module._ESTIMATED_FSU,
        edge_shear_out_module._ZERO_SHEAR_LOAD,
        net_section_module._ZERO_TENSION_LOAD,
    ):
        keys.add(f"gui.joint.warning.{warning}")
    keys.add(f"gui.joint.basis.{edge_shear_out_module._NOT_APPLICABLE_BASIS}")
    for key in keys:
        english = catalogs["en"][key]
        czech = catalogs["cs"][key]
        assert english != ""
        assert czech != ""
        assert english != czech


def test_window_languages_agree_on_rows_and_leave_empty_reserve_factors_blank(
    qapp: QApplication,
    tmp_path: Path,
) -> None:
    window = _window(qapp, tmp_path)
    path = tmp_path / "public-joint.nytx"
    save_nytx(_with_far_edge(synthetic_shear_document()), path)
    window.open_path(path)
    window.run_analysis()
    _settle(qapp, lambda: window.action_run.isEnabled() and window.session.result is not None)
    table = window.findChild(QTableWidget, "shear_check_table")
    assert isinstance(table, QTableWidget)
    view = joint_assessment_view(window.session.document, window.session.result)
    direct = assess_joint_bundle(window.session.document, window.session.result, None)
    assert [row.check_id for row in view.rows] == list(direct.summary.required_check_ids)
    assert table.rowCount() == len(view.rows)

    kind_text = translate("en", "gui.joint.kind.edge_shear_out")
    row_index = next(
        index
        for index in range(table.rowCount())
        if _cell(table, index, 0) == kind_text and _cell(table, index, 1) == "F1 / L1"
    )
    assert _cell(table, row_index, 2) == ""
    assert _cell(table, row_index, 3) == ""
    reserve_factor = _cell(table, row_index, 4)
    assert reserve_factor == ""
    for forbidden in _FORBIDDEN_EMPTY_RF:
        assert forbidden not in reserve_factor
    status = _cell(table, row_index, 5)
    assert status == "Not applicable"
    for index, row in enumerate(view.rows):
        if row.reserve_factor is None:
            blank = _cell(table, index, 4)
            assert blank == ""
            for forbidden in _FORBIDDEN_EMPTY_RF:
                assert forbidden not in blank

    english_rows = table.rowCount()
    english_status = status
    english_kind = _cell(table, row_index, 0)
    window.set_locale("cs")
    _settle(qapp)
    assert table.rowCount() == english_rows
    assert _cell(table, row_index, 5) == "Nepoužitelné"
    assert _cell(table, row_index, 5) != english_status
    assert _cell(table, row_index, 0) != english_kind
    assert _cell(table, row_index, 4) == ""
    window.set_locale("en")
    _settle(qapp)
    _close(window)
