"""Immutable R0 group and fastener-force results in canonical N, mm, N·mm."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class FastenerForceResult:
    """Transferred force at one fastener, split into direct and moment parts.

    Coordinates are millimetres. Force components and ``magnitude_n`` are
    newtons. ``weight`` is the same dimensionless relative share supplied
    on the input point. ``x_from_centroid_mm`` and ``y_from_centroid_mm``
    are offsets from the weighted centroid (``X_i``, ``Y_i``).

    ``qx_n`` and ``qy_n`` are the vector sum of the direct and moment
    components. ``magnitude_n`` is the Euclidean norm of that sum, not the
    sum of the component magnitudes.
    """

    fastener_id: str
    x_mm: float
    y_mm: float
    weight: float
    x_from_centroid_mm: float
    y_from_centroid_mm: float
    direct_qx_n: float
    direct_qy_n: float
    moment_qx_n: float
    moment_qy_n: float
    qx_n: float
    qy_n: float
    magnitude_n: float


@dataclass(frozen=True, slots=True)
class ReducedPlanarLoad:
    """Statically equivalent in-plane load in canonical N and N·mm.

    ``fx_n`` and ``fy_n`` are the resultant force. ``mz_origin_n_mm`` is
    the total moment about the model origin, including free couples.
    ``mz_centroid_n_mm`` is that moment transferred to the weighted
    centroid: ``Mz,C = Mz,O - x_C Fy + y_C Fx``.
    """

    fx_n: float
    fy_n: float
    mz_origin_n_mm: float
    mz_centroid_n_mm: float


@dataclass(frozen=True, slots=True)
class EquilibriumResiduals:
    """Force and moment imbalance of the computed fastener forces.

    Absolute residuals are newtons and newton-millimetres. Relative
    residuals are dimensionless. Scales are the denominators stated
    in the Theory Manual, chapter Load distribution; they never alter fastener
    forces.
    """

    sum_qx_n: float
    sum_qy_n: float
    force_residual_fx_n: float
    force_residual_fy_n: float
    moment_residual_origin_n_mm: float
    moment_residual_centroid_n_mm: float
    relative_force_residual: float
    relative_moment_residual: float
    force_scale_n: float
    moment_scale_n_mm: float
    length_ref_mm: float


@dataclass(frozen=True, slots=True)
class RigidPlanarGroupResult:
    """Complete R0 result for one rigid planar fastener group.

    ``j_w_mm2`` is ``Σ w_i (X_i² + Y_i²)``. Relative weights are
    dimensionless, so this polar moment is in mm². Fastener rows keep the
    input order. The method does not report physical displacements.
    """

    method_id: str
    method_revision: str
    fasteners: tuple[FastenerForceResult, ...]
    centroid_x_mm: float
    centroid_y_mm: float
    total_weight: float
    j_w_mm2: float
    reduced_load: ReducedPlanarLoad
    residuals: EquilibriumResiduals
