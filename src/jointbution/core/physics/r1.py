"""R1 scalar-stiffness solver for a rigid planar connector group.

The model and sign convention are defined in ``docs/FYZIKA_A_METODY.md``,
sections 2 and 4, revision 0.1. Validation anchors are specified in
``docs/VALIDACE_A_PLAN.md``, section 2. R1 uses physical isotropic connector
stiffness in N/mm and therefore returns displacements as well as forces.
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import dataclass

import numpy as np
import numpy.typing as npt

from jointbution.core.errors import DomainError
from jointbution.core.geometry import (
    InvalidScalarStiffnessGroupError,
    ScalarStiffnessFastener,
)
from jointbution.core.loads import FreeMoment, PlanarForce
from jointbution.core.results import (
    EquilibriumResiduals,
    R1MatrixDiagnostics,
    ReducedPlanarLoad,
    RigidBodyDisplacement,
    ScalarStiffnessFastenerResult,
    ScalarStiffnessGroupResult,
)

R1_METHOD_ID = "r1_scalar_stiffness"
R1_METHOD_REVISION = "0.1"

# A scaled condition number above 1e8 can consume about eight decimal digits
# in double precision. It is a warning, never a physical acceptance criterion.
R1_CONDITION_WARNING_LIMIT = 1.0e8

_FORCE_RESIDUAL_REF_N = 1.0
_LENGTH_RESIDUAL_FLOOR_MM = 1.0
_MOMENT_RESIDUAL_REF_N_MM = 1.0


class R1LoadedMechanismError(DomainError):
    """The physical connector layout cannot resist the applied load."""


class R1NumericalError(DomainError):
    """A finite R1 input could not be assembled or solved reliably."""


def _require_tuple_of[T](value: object, item_type: type[T], field: str) -> tuple[T, ...]:
    if not isinstance(value, tuple):
        raise InvalidScalarStiffnessGroupError(
            "INVALID_COLLECTION_TYPE",
            f"{field} must be a tuple, not {type(value).__name__}.",
        )
    items: list[T] = []
    for item in value:
        if not isinstance(item, item_type):
            raise InvalidScalarStiffnessGroupError(
                "INVALID_COLLECTION_TYPE",
                f"{field} entries must be {item_type.__name__} instances, "
                f"not {type(item).__name__}.",
            )
        items.append(item)
    return tuple(items)


@dataclass(frozen=True, slots=True)
class ScalarStiffnessGroupInput:
    """Immutable R1 request in canonical N, mm, N/mm and N*mm."""

    fasteners: tuple[ScalarStiffnessFastener, ...]
    forces: tuple[PlanarForce, ...] = ()
    free_moments: tuple[FreeMoment, ...] = ()

    def __post_init__(self) -> None:
        fasteners = _require_tuple_of(
            self.fasteners,
            ScalarStiffnessFastener,
            "fasteners",
        )
        forces = _require_tuple_of(self.forces, PlanarForce, "forces")
        free_moments = _require_tuple_of(
            self.free_moments,
            FreeMoment,
            "free_moments",
        )
        if not fasteners:
            raise InvalidScalarStiffnessGroupError(
                "EMPTY_GROUP",
                "An R1 scalar-stiffness group must contain at least one connector.",
            )
        seen: set[str] = set()
        for point in fasteners:
            if point.fastener_id in seen:
                raise InvalidScalarStiffnessGroupError(
                    "DUPLICATE_FASTENER_ID",
                    f"fastener_id {point.fastener_id!r} is duplicated; "
                    "identities must be unique.",
                )
            seen.add(point.fastener_id)
        object.__setattr__(self, "fasteners", fasteners)
        object.__setattr__(self, "forces", forces)
        object.__setattr__(self, "free_moments", free_moments)


def _finite_fsum(values: Iterable[float], label: str) -> float:
    try:
        result = math.fsum(values)
    except (OverflowError, ValueError) as exc:
        raise R1NumericalError(
            "NON_FINITE_ASSEMBLY",
            f"{label} overflowed during R1 assembly.",
        ) from exc
    if not math.isfinite(result):
        raise R1NumericalError(
            "NON_FINITE_ASSEMBLY",
            f"{label} is not finite after R1 assembly.",
        )
    return result


def _require_finite_result(value: float, label: str) -> float:
    if not math.isfinite(value):
        raise R1NumericalError(
            "NON_FINITE_RESULT",
            f"{label} is not finite after the R1 solve.",
        )
    return value


def _stiffness_centre_and_offsets(
    fasteners: tuple[ScalarStiffnessFastener, ...],
    total_stiffness_n_per_mm: float,
) -> tuple[float, float, tuple[tuple[float, float], ...]]:
    first = fasteners[0]
    all_coincident = all(
        point.x_mm == first.x_mm and point.y_mm == first.y_mm
        for point in fasteners[1:]
    )
    if all_coincident:
        return (
            first.x_mm,
            first.y_mm,
            tuple((0.0, 0.0) for _point in fasteners),
        )

    # The anchored form avoids forming k*x at a distant global origin.
    centre_dx_mm = _finite_fsum(
        (
            (point.stiffness_n_per_mm / total_stiffness_n_per_mm)
            * (point.x_mm - first.x_mm)
            for point in fasteners
        ),
        "stiffness-centre x offset",
    )
    centre_dy_mm = _finite_fsum(
        (
            (point.stiffness_n_per_mm / total_stiffness_n_per_mm)
            * (point.y_mm - first.y_mm)
            for point in fasteners
        ),
        "stiffness-centre y offset",
    )
    centre_x_mm = _require_finite_result(first.x_mm + centre_dx_mm, "stiffness centre x")
    centre_y_mm = _require_finite_result(first.y_mm + centre_dy_mm, "stiffness centre y")
    offsets: list[tuple[float, float]] = []
    for point in fasteners:
        offset_x_mm = _require_finite_result(
            point.x_mm - centre_x_mm,
            f"connector {point.fastener_id} x offset",
        )
        offset_y_mm = _require_finite_result(
            point.y_mm - centre_y_mm,
            f"connector {point.fastener_id} y offset",
        )
        offsets.append((offset_x_mm, offset_y_mm))
    return centre_x_mm, centre_y_mm, tuple(offsets)


def _reduce_applied_load(
    *,
    forces: tuple[PlanarForce, ...],
    free_moments: tuple[FreeMoment, ...],
    centre_x_mm: float,
    centre_y_mm: float,
) -> ReducedPlanarLoad:
    fx_n = _finite_fsum((force.fx_n for force in forces), "resultant Fx")
    fy_n = _finite_fsum((force.fy_n for force in forces), "resultant Fy")
    mz_origin_n_mm = _finite_fsum(
        (
            *(force.x_mm * force.fy_n - force.y_mm * force.fx_n for force in forces),
            *(moment.mz_n_mm for moment in free_moments),
        ),
        "resultant moment about origin",
    )
    # Reduce directly about C so a remote origin does not subtract large moments.
    mz_centre_n_mm = _finite_fsum(
        (
            *(
                (force.x_mm - centre_x_mm) * force.fy_n
                - (force.y_mm - centre_y_mm) * force.fx_n
                for force in forces
            ),
            *(moment.mz_n_mm for moment in free_moments),
        ),
        "resultant moment about stiffness centre",
    )
    return ReducedPlanarLoad(
        fx_n=fx_n,
        fy_n=fy_n,
        mz_origin_n_mm=mz_origin_n_mm,
        mz_centroid_n_mm=mz_centre_n_mm,
    )


def _assemble_scaled_matrix(
    *,
    fasteners: tuple[ScalarStiffnessFastener, ...],
    offsets: tuple[tuple[float, float], ...],
    reference_length_mm: float,
) -> npt.NDArray[np.float64]:
    matrix = np.zeros((3, 3), dtype=np.float64)
    for point, (offset_x_mm, offset_y_mm) in zip(fasteners, offsets, strict=True):
        b_scaled = np.array(
            [
                [1.0, 0.0, -offset_y_mm / reference_length_mm],
                [0.0, 1.0, offset_x_mm / reference_length_mm],
            ],
            dtype=np.float64,
        )
        matrix += point.stiffness_n_per_mm * (b_scaled.T @ b_scaled)
    if not bool(np.all(np.isfinite(matrix))):
        raise R1NumericalError(
            "NON_FINITE_ASSEMBLY",
            "The scaled R1 group stiffness matrix contains a non-finite value.",
        )
    return matrix


def _matrix_tuple(
    matrix: npt.NDArray[np.float64],
) -> tuple[
    tuple[float, float, float],
    tuple[float, float, float],
    tuple[float, float, float],
]:
    return (
        (float(matrix[0, 0]), float(matrix[0, 1]), float(matrix[0, 2])),
        (float(matrix[1, 0]), float(matrix[1, 1]), float(matrix[1, 2])),
        (float(matrix[2, 0]), float(matrix[2, 1]), float(matrix[2, 2])),
    )


def solve_scalar_stiffness_group(
    request: ScalarStiffnessGroupInput,
) -> ScalarStiffnessGroupResult:
    """Solve the documented three-DOF R1 model without inverse or regularization.

    Reported connector forces use the R0 convention: their resultant equals the
    applied in-plane load. Connected members are rigid in plane; connectors are
    linear, isotropic and strictly positive. Clearance, slip, contact, plate
    flexibility and strength are outside this method.
    """

    if not isinstance(request, ScalarStiffnessGroupInput):
        raise InvalidScalarStiffnessGroupError(
            "INVALID_REQUEST_TYPE",
            "request must be a ScalarStiffnessGroupInput instance.",
        )

    fasteners = request.fasteners
    total_stiffness_n_per_mm = _finite_fsum(
        (point.stiffness_n_per_mm for point in fasteners),
        "total connector stiffness",
    )
    centre_x_mm, centre_y_mm, offsets = _stiffness_centre_and_offsets(
        fasteners,
        total_stiffness_n_per_mm,
    )
    polar_stiffness_n_mm = _finite_fsum(
        (
            point.stiffness_n_per_mm
            * (offset_x_mm * offset_x_mm + offset_y_mm * offset_y_mm)
            for point, (offset_x_mm, offset_y_mm) in zip(
                fasteners,
                offsets,
                strict=True,
            )
        ),
        "polar connector stiffness",
    )
    max_radius_mm = max(math.hypot(x_mm, y_mm) for x_mm, y_mm in offsets)
    reference_length_mm = max(max_radius_mm, _LENGTH_RESIDUAL_FLOOR_MM)
    reduced_load = _reduce_applied_load(
        forces=request.forces,
        free_moments=request.free_moments,
        centre_x_mm=centre_x_mm,
        centre_y_mm=centre_y_mm,
    )
    scaled_matrix = _assemble_scaled_matrix(
        fasteners=fasteners,
        offsets=offsets,
        reference_length_mm=reference_length_mm,
    )

    if polar_stiffness_n_mm == 0.0:
        if reduced_load.mz_centroid_n_mm != 0.0:
            raise R1LoadedMechanismError(
                "LOADED_MECHANISM",
                "The one-location connector group cannot resist the applied "
                "moment about its stiffness centre.",
            )
        ux_mm = reduced_load.fx_n / total_stiffness_n_per_mm
        uy_mm = reduced_load.fy_n / total_stiffness_n_per_mm
        theta_z_rad: float | None = None
        theta_for_force_rad = 0.0
        numerical_rank = 2
        condition_number: float | None = None
        rotation_determined = False
        is_ill_conditioned = False
    else:
        scaled_load = np.array(
            [
                reduced_load.fx_n,
                reduced_load.fy_n,
                reduced_load.mz_centroid_n_mm / reference_length_mm,
            ],
            dtype=np.float64,
        )
        try:
            numerical_rank = int(np.linalg.matrix_rank(scaled_matrix))
            condition_number_value = float(np.linalg.cond(scaled_matrix))
            scaled_displacement = np.linalg.solve(scaled_matrix, scaled_load)
        except np.linalg.LinAlgError as exc:
            raise R1NumericalError(
                "LINEAR_SOLVE_FAILED",
                "The structurally stable R1 matrix could not be solved.",
            ) from exc
        if not math.isfinite(condition_number_value) or not bool(
            np.all(np.isfinite(scaled_displacement))
        ):
            raise R1NumericalError(
                "NON_FINITE_RESULT",
                "The R1 matrix diagnostic or displacement is not finite.",
            )
        ux_mm = float(scaled_displacement[0])
        uy_mm = float(scaled_displacement[1])
        theta_for_force_rad = float(scaled_displacement[2]) / reference_length_mm
        theta_z_rad = theta_for_force_rad
        condition_number = condition_number_value
        rotation_determined = True
        is_ill_conditioned = condition_number > R1_CONDITION_WARNING_LIMIT

    ux_mm = _require_finite_result(ux_mm, "u_x")
    uy_mm = _require_finite_result(uy_mm, "u_y")
    theta_for_force_rad = _require_finite_result(theta_for_force_rad, "theta_z")

    fastener_results: list[ScalarStiffnessFastenerResult] = []
    energy_terms: list[float] = []
    for point, (offset_x_mm, offset_y_mm) in zip(fasteners, offsets, strict=True):
        displacement_x_mm = _require_finite_result(
            ux_mm - theta_for_force_rad * offset_y_mm,
            f"connector {point.fastener_id} displacement x",
        )
        displacement_y_mm = _require_finite_result(
            uy_mm + theta_for_force_rad * offset_x_mm,
            f"connector {point.fastener_id} displacement y",
        )
        qx_n = _require_finite_result(
            point.stiffness_n_per_mm * displacement_x_mm,
            f"connector {point.fastener_id} force x",
        )
        qy_n = _require_finite_result(
            point.stiffness_n_per_mm * displacement_y_mm,
            f"connector {point.fastener_id} force y",
        )
        magnitude_n = _require_finite_result(
            math.hypot(qx_n, qy_n),
            f"connector {point.fastener_id} force magnitude",
        )
        energy_terms.append(
            0.5
            * point.stiffness_n_per_mm
            * (displacement_x_mm * displacement_x_mm + displacement_y_mm * displacement_y_mm)
        )
        fastener_results.append(
            ScalarStiffnessFastenerResult(
                fastener_id=point.fastener_id,
                x_mm=point.x_mm,
                y_mm=point.y_mm,
                stiffness_n_per_mm=point.stiffness_n_per_mm,
                x_from_stiffness_center_mm=offset_x_mm,
                y_from_stiffness_center_mm=offset_y_mm,
                displacement_x_mm=displacement_x_mm,
                displacement_y_mm=displacement_y_mm,
                qx_n=qx_n,
                qy_n=qy_n,
                magnitude_n=magnitude_n,
            )
        )

    fastener_tuple = tuple(fastener_results)
    strain_energy_n_mm = _finite_fsum(energy_terms, "strain energy")
    if strain_energy_n_mm < 0.0:
        raise R1NumericalError(
            "NEGATIVE_STRAIN_ENERGY",
            "The R1 strain energy is negative.",
        )
    generalized_external_work_n_mm = _require_finite_result(
        reduced_load.fx_n * ux_mm
        + reduced_load.fy_n * uy_mm
        + reduced_load.mz_centroid_n_mm * theta_for_force_rad,
        "generalized external work",
    )
    residuals = _equilibrium_residuals(
        fasteners=fastener_tuple,
        forces=request.forces,
        free_moments=request.free_moments,
        reduced_load=reduced_load,
        offsets=offsets,
    )
    return ScalarStiffnessGroupResult(
        method_id=R1_METHOD_ID,
        method_revision=R1_METHOD_REVISION,
        fasteners=fastener_tuple,
        stiffness_center_x_mm=centre_x_mm,
        stiffness_center_y_mm=centre_y_mm,
        total_stiffness_n_per_mm=total_stiffness_n_per_mm,
        polar_stiffness_n_mm=polar_stiffness_n_mm,
        reduced_load=reduced_load,
        displacement=RigidBodyDisplacement(
            ux_at_stiffness_center_mm=ux_mm,
            uy_at_stiffness_center_mm=uy_mm,
            theta_z_rad=theta_z_rad,
        ),
        strain_energy_n_mm=strain_energy_n_mm,
        generalized_external_work_n_mm=generalized_external_work_n_mm,
        diagnostics=R1MatrixDiagnostics(
            scaled_group_stiffness_n_per_mm=_matrix_tuple(scaled_matrix),
            reference_length_mm=reference_length_mm,
            numerical_rank=numerical_rank,
            condition_number=condition_number,
            condition_warning_limit=R1_CONDITION_WARNING_LIMIT,
            is_ill_conditioned=is_ill_conditioned,
            rotation_determined=rotation_determined,
        ),
        residuals=residuals,
    )


def _equilibrium_residuals(
    *,
    fasteners: tuple[ScalarStiffnessFastenerResult, ...],
    forces: tuple[PlanarForce, ...],
    free_moments: tuple[FreeMoment, ...],
    reduced_load: ReducedPlanarLoad,
    offsets: tuple[tuple[float, float], ...],
) -> EquilibriumResiduals:
    sum_qx_n = _finite_fsum((item.qx_n for item in fasteners), "sum of connector Qx")
    sum_qy_n = _finite_fsum((item.qy_n for item in fasteners), "sum of connector Qy")
    force_residual_fx_n = sum_qx_n - reduced_load.fx_n
    force_residual_fy_n = sum_qy_n - reduced_load.fy_n
    moment_residual_origin_n_mm = _finite_fsum(
        (item.x_mm * item.qy_n - item.y_mm * item.qx_n for item in fasteners),
        "connector moment about origin",
    ) - reduced_load.mz_origin_n_mm
    moment_residual_centre_n_mm = _finite_fsum(
        (
            item.x_from_stiffness_center_mm * item.qy_n
            - item.y_from_stiffness_center_mm * item.qx_n
            for item in fasteners
        ),
        "connector moment about stiffness centre",
    ) - reduced_load.mz_centroid_n_mm

    max_radius_mm = max(math.hypot(x_mm, y_mm) for x_mm, y_mm in offsets)
    length_ref_mm = max(max_radius_mm, _LENGTH_RESIDUAL_FLOOR_MM)
    sum_applied_force_n = _finite_fsum(
        (math.hypot(force.fx_n, force.fy_n) for force in forces),
        "sum of applied force magnitudes",
    )
    sum_transferred_n = _finite_fsum(
        (item.magnitude_n for item in fasteners),
        "sum of transferred force magnitudes",
    )
    force_scale_n = max(sum_applied_force_n, sum_transferred_n, _FORCE_RESIDUAL_REF_N)
    relative_force_residual = (
        math.hypot(force_residual_fx_n, force_residual_fy_n) / force_scale_n
    )
    sum_applied_moment_n_mm = _finite_fsum(
        (
            *(abs(force.x_mm * force.fy_n - force.y_mm * force.fx_n) for force in forces),
            *(abs(moment.mz_n_mm) for moment in free_moments),
        ),
        "sum of applied moment magnitudes",
    )
    moment_scale_n_mm = max(
        sum_applied_moment_n_mm,
        length_ref_mm * sum_transferred_n,
        _MOMENT_RESIDUAL_REF_N_MM,
    )
    relative_moment_residual = abs(moment_residual_origin_n_mm) / moment_scale_n_mm
    return EquilibriumResiduals(
        sum_qx_n=sum_qx_n,
        sum_qy_n=sum_qy_n,
        force_residual_fx_n=force_residual_fx_n,
        force_residual_fy_n=force_residual_fy_n,
        moment_residual_origin_n_mm=moment_residual_origin_n_mm,
        moment_residual_centroid_n_mm=moment_residual_centre_n_mm,
        relative_force_residual=relative_force_residual,
        relative_moment_residual=relative_moment_residual,
        force_scale_n=force_scale_n,
        moment_scale_n_mm=moment_scale_n_mm,
        length_ref_mm=length_ref_mm,
    )
