"""Immutable results for the R1 scalar-stiffness planar group."""

from __future__ import annotations

from dataclasses import dataclass

from jointbution.core.results.rigid_planar import EquilibriumResiduals, ReducedPlanarLoad


@dataclass(frozen=True, slots=True)
class RigidBodyDisplacement:
    """Relative rigid-body motion evaluated at the stiffness centre.

    Translations are millimetres and ``theta_z_rad`` is radians. ``None`` means
    that rotation is physically undetermined for a one-location group.
    """

    ux_at_stiffness_center_mm: float
    uy_at_stiffness_center_mm: float
    theta_z_rad: float | None


@dataclass(frozen=True, slots=True)
class ScalarStiffnessFastenerResult:
    """R1 displacement and transferred force at one connector."""

    fastener_id: str
    x_mm: float
    y_mm: float
    stiffness_n_per_mm: float
    x_from_stiffness_center_mm: float
    y_from_stiffness_center_mm: float
    displacement_x_mm: float
    displacement_y_mm: float
    qx_n: float
    qy_n: float
    magnitude_n: float


@dataclass(frozen=True, slots=True)
class R1MatrixDiagnostics:
    """Scaled 3-DOF matrix diagnostics; matrix entries are N/mm."""

    scaled_group_stiffness_n_per_mm: tuple[
        tuple[float, float, float],
        tuple[float, float, float],
        tuple[float, float, float],
    ]
    reference_length_mm: float
    numerical_rank: int
    condition_number: float | None
    condition_warning_limit: float
    is_ill_conditioned: bool
    rotation_determined: bool


@dataclass(frozen=True, slots=True)
class ScalarStiffnessGroupResult:
    """Complete R1 result in canonical N, mm, N/mm, N*mm and radians."""

    method_id: str
    method_revision: str
    fasteners: tuple[ScalarStiffnessFastenerResult, ...]
    stiffness_center_x_mm: float
    stiffness_center_y_mm: float
    total_stiffness_n_per_mm: float
    polar_stiffness_n_mm: float
    reduced_load: ReducedPlanarLoad
    displacement: RigidBodyDisplacement
    strain_energy_n_mm: float
    generalized_external_work_n_mm: float
    diagnostics: R1MatrixDiagnostics
    residuals: EquilibriumResiduals
