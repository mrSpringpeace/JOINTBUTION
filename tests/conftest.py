"""Shared synthetic builders for stage-A tests and R0 cases."""

from __future__ import annotations

import os
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from jointbution.core import (
    R1_METHOD_ID,
    R1_METHOD_REVISION,
    AnalysisSettings,
    FastenerForceResult,
    FastenerPoint,
    FreeMoment,
    PlanarForce,
    PlanarForceDefinition,
    Project,
    ProjectDocument,
    Provenance,
    Quantity,
    RigidPlanarDefinition,
    RigidPlanarFastenerDefinition,
    RigidPlanarGroupInput,
    RigidPlanarGroupResult,
    ScalarStiffnessFastener,
    ScalarStiffnessFastenerResult,
    ScalarStiffnessGroupInput,
    ScalarStiffnessGroupResult,
    UnitSystem,
    solve_rigid_planar_group,
    solve_scalar_stiffness_group,
)

ROOT = Path(__file__).resolve().parents[1]
SYNTHETIC = ROOT / "tests" / "fixtures" / "synthetic"

R0_ANALYTIC_REL = 1e-9
R0_ANALYTIC_ABS = 1e-8
R0_EQUILIBRIUM_LIMIT = 1e-10
R1_ANALYTIC_REL = 1e-9
R1_ANALYTIC_ABS = 1e-8
R1_EQUILIBRIUM_LIMIT = 1e-10


def r0_fastener(
    fastener_id: str,
    x_mm: float,
    y_mm: float,
    weight: float = 1.0,
) -> FastenerPoint:
    return FastenerPoint(
        fastener_id=fastener_id,
        x_mm=x_mm,
        y_mm=y_mm,
        weight=weight,
    )


def r0_force(fx_n: float, fy_n: float, x_mm: float, y_mm: float) -> PlanarForce:
    return PlanarForce(fx_n=fx_n, fy_n=fy_n, x_mm=x_mm, y_mm=y_mm)


def r0_moment(mz_n_mm: float) -> FreeMoment:
    return FreeMoment(mz_n_mm=mz_n_mm)


def r0_square_points(a_mm: float, weight: float = 1.0) -> tuple[FastenerPoint, ...]:
    return (
        r0_fastener("NE", a_mm, a_mm, weight),
        r0_fastener("NW", -a_mm, a_mm, weight),
        r0_fastener("SW", -a_mm, -a_mm, weight),
        r0_fastener("SE", a_mm, -a_mm, weight),
    )


def r0_solve(
    fasteners: tuple[FastenerPoint, ...],
    forces: tuple[PlanarForce, ...] = (),
    free_moments: tuple[FreeMoment, ...] = (),
) -> RigidPlanarGroupResult:
    return solve_rigid_planar_group(
        RigidPlanarGroupInput(
            fasteners=fasteners,
            forces=forces,
            free_moments=free_moments,
        )
    )


def r0_by_id(result: RigidPlanarGroupResult) -> dict[str, FastenerForceResult]:
    return {item.fastener_id: item for item in result.fasteners}


def assert_r0_equilibrium(
    result: RigidPlanarGroupResult,
    *,
    limit: float = R0_EQUILIBRIUM_LIMIT,
) -> None:
    residuals = result.residuals
    assert residuals.relative_force_residual <= limit
    assert residuals.relative_moment_residual <= limit
    assert residuals.force_scale_n > 0.0
    assert residuals.moment_scale_n_mm > 0.0
    assert residuals.length_ref_mm > 0.0


def r1_fastener(
    fastener_id: str,
    x_mm: float,
    y_mm: float,
    stiffness_n_per_mm: float = 1000.0,
) -> ScalarStiffnessFastener:
    return ScalarStiffnessFastener(
        fastener_id=fastener_id,
        x_mm=x_mm,
        y_mm=y_mm,
        stiffness_n_per_mm=stiffness_n_per_mm,
    )


def r1_square_points(
    a_mm: float,
    stiffness_n_per_mm: float = 1000.0,
) -> tuple[ScalarStiffnessFastener, ...]:
    return (
        r1_fastener("NE", a_mm, a_mm, stiffness_n_per_mm),
        r1_fastener("NW", -a_mm, a_mm, stiffness_n_per_mm),
        r1_fastener("SW", -a_mm, -a_mm, stiffness_n_per_mm),
        r1_fastener("SE", a_mm, -a_mm, stiffness_n_per_mm),
    )


def r1_solve(
    fasteners: tuple[ScalarStiffnessFastener, ...],
    forces: tuple[PlanarForce, ...] = (),
    free_moments: tuple[FreeMoment, ...] = (),
) -> ScalarStiffnessGroupResult:
    return solve_scalar_stiffness_group(
        ScalarStiffnessGroupInput(
            fasteners=fasteners,
            forces=forces,
            free_moments=free_moments,
        )
    )


def r1_by_id(
    result: ScalarStiffnessGroupResult,
) -> dict[str, ScalarStiffnessFastenerResult]:
    return {item.fastener_id: item for item in result.fasteners}


def assert_r1_equilibrium(
    result: ScalarStiffnessGroupResult,
    *,
    limit: float = R1_EQUILIBRIUM_LIMIT,
) -> None:
    assert result.residuals.relative_force_residual <= limit
    assert result.residuals.relative_moment_residual <= limit


def make_minimal_document() -> ProjectDocument:
    def quantity(value: float, unit: str) -> Quantity:
        return Quantity(
            value=value,
            unit=unit,
            provenance=Provenance.USER_PROVIDED,
            confidence=1.0,
        )

    return ProjectDocument(
        project=Project(
            project_id="synthetic-project-0001",
            name="Synthetic minimal joint",
            part_designation=None,
            drawing_number=None,
            revision=None,
            notes=None,
            unit_system=UnitSystem.SI,
        ),
        input_revision=0,
        analysis_settings=AnalysisSettings(
            method_id="r0",
            method_revision="0.1",
        ),
        analysis_input=RigidPlanarDefinition(
            fasteners=tuple(
                RigidPlanarFastenerDefinition(
                    fastener_id=fastener_id,
                    x=quantity(x_mm, "mm"),
                    y=quantity(y_mm, "mm"),
                    relative_weight=quantity(1.0, "dimensionless"),
                )
                for fastener_id, x_mm, y_mm in (
                    ("F1", -10.0, -10.0),
                    ("F2", -10.0, 10.0),
                    ("F3", 10.0, -10.0),
                    ("F4", 10.0, 10.0),
                )
            ),
            forces=(
                PlanarForceDefinition(
                    load_id="L1",
                    fx=quantity(10000.0, "N"),
                    fy=quantity(0.0, "N"),
                    x=quantity(0.0, "mm"),
                    y=quantity(0.0, "mm"),
                ),
            ),
        ),
    )


def user_quantity(
    value: float,
    unit: str,
    *,
    provenance: Provenance = Provenance.USER_PROVIDED,
    confidence: float = 1.0,
    source: str | None = None,
    warnings: tuple[str, ...] = (),
) -> Quantity:
    return Quantity(
        value=value,
        unit=unit,
        provenance=provenance,
        confidence=confidence,
        source=source,
        warnings=warnings,
    )


def make_r1_a01_document() -> ProjectDocument:
    """Authored A01 square: four 1000 N/mm connectors, Fx=10000 N."""

    document = make_minimal_document()
    stiffness = user_quantity(1000.0, "N/mm")
    fasteners = tuple(
        replace(item, scalar_stiffness=stiffness) for item in document.analysis_input.fasteners
    )
    return replace(
        document,
        analysis_settings=AnalysisSettings(
            method_id=R1_METHOD_ID,
            method_revision=R1_METHOD_REVISION,
        ),
        analysis_input=replace(document.analysis_input, fasteners=fasteners),
    )


def make_r1_rank2_document() -> ProjectDocument:
    """Authored one-location R1 group with undetermined rotation."""

    return ProjectDocument(
        project=Project(
            project_id="synthetic-r1-rank2",
            name="Synthetic R1 rank-2 joint",
            part_designation=None,
            drawing_number=None,
            revision=None,
            notes=None,
            unit_system=UnitSystem.SI,
        ),
        input_revision=0,
        analysis_settings=AnalysisSettings(
            method_id=R1_METHOD_ID,
            method_revision=R1_METHOD_REVISION,
        ),
        analysis_input=RigidPlanarDefinition(
            fasteners=(
                RigidPlanarFastenerDefinition(
                    fastener_id="only",
                    x=user_quantity(4.0, "mm"),
                    y=user_quantity(-3.0, "mm"),
                    relative_weight=user_quantity(1.0, "dimensionless"),
                    scalar_stiffness=user_quantity(500.0, "N/mm"),
                ),
            ),
            forces=(
                PlanarForceDefinition(
                    load_id="L1",
                    fx=user_quantity(1000.0, "N"),
                    fy=user_quantity(-500.0, "N"),
                    x=user_quantity(4.0, "mm"),
                    y=user_quantity(-3.0, "mm"),
                ),
            ),
        ),
    )


@pytest.fixture
def minimal_document() -> ProjectDocument:
    return make_minimal_document()


@pytest.fixture
def r1_a01_document() -> ProjectDocument:
    return make_r1_a01_document()


@pytest.fixture(scope="session")
def qapp() -> Iterator[object]:
    """Session-scoped offscreen QApplication. Created only when a GUI test requests it."""

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    existing = QApplication.instance()
    if existing is None:
        app = QApplication(["jointbution-gui-tests"])
    elif isinstance(existing, QApplication):
        app = existing
    else:
        raise RuntimeError("A non-widget QCoreApplication is already active.")
    app.setQuitOnLastWindowClosed(False)
    yield app


@pytest.fixture(autouse=True)
def _dispose_top_level_widgets(request: pytest.FixtureRequest) -> Iterator[None]:
    """Delete windows and dialogs a GUI test leaves behind.

    Closed but undeleted widgets accumulate in the session QApplication and
    make every later palette or language change slower.
    """

    yield
    if "qapp" not in request.fixturenames:
        return
    from PySide6.QtCore import QCoreApplication, QEvent
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance()
    if not isinstance(app, QApplication):
        return
    # No close(): the test owns closing (dirty guard, worker join).
    for widget in app.topLevelWidgets():
        widget.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    app.processEvents()


def isolated_gui_preferences(tmp_path: Path, ini_name: str = "ui-preferences.ini") -> object:
    """Build a GuiPreferences adapter on a temporary INI, never the host store."""

    from PySide6.QtCore import QSettings

    from jointbution.gui.settings import GuiPreferences

    ini_path = tmp_path / ini_name
    settings = QSettings(str(ini_path), QSettings.Format.IniFormat)
    settings.setFallbacksEnabled(False)
    return GuiPreferences(settings)
