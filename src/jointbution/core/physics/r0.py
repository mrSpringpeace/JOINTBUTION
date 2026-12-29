"""R0 closed-form solver for a rigid planar fastener group.

Relative weights only. The method does not emit physical displacements or
a connector stiffness in N/mm.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from jointbution.core.errors import DomainError
from jointbution.core.geometry import FastenerPoint
from jointbution.core.loads import FreeMoment, PlanarForce
from jointbution.core.results import (
    EquilibriumResiduals,
    FastenerForceResult,
    ReducedPlanarLoad,
    RigidPlanarGroupResult,
)

R0_METHOD_ID = "r0"
R0_METHOD_REVISION = "0.1"

# Residual denominators for the unloaded state. They never correct forces.
# Canonical units: 1 N, 1 mm, 1 N·mm (docs/VALIDACE_A_PLAN.md section 6).
_FORCE_RESIDUAL_REF_N = 1.0
_LENGTH_RESIDUAL_FLOOR_MM = 1.0
_MOMENT_RESIDUAL_REF_N_MM = 1.0


class InvalidRigidGroupError(DomainError):
    """The fastener collection is empty, duplicated, or wrongly typed."""


class LoadedMechanismError(DomainError):
    """The group cannot resist the applied moment about its centroid."""


def _require_tuple_of[T](value: object, item_type: type[T], field: str) -> tuple[T, ...]:
    if not isinstance(value, tuple):
        raise InvalidRigidGroupError(
            "INVALID_COLLECTION_TYPE",
            f"{field} must be a tuple, not {type(value).__name__}.",
        )
    items: list[T] = []
    for item in value:
        if not isinstance(item, item_type):
            raise InvalidRigidGroupError(
                "INVALID_COLLECTION_TYPE",
                f"{field} entries must be {item_type.__name__} instances, "
                f"not {type(item).__name__}.",
            )
        items.append(item)
    return tuple(items)


@dataclass(frozen=True, slots=True)
class RigidPlanarGroupInput:
    """Immutable R0 request. Collections are tuples with no shared mutable state.

    Fastener coordinates and force application points are millimetres.
    Force components are newtons. Free couples are newton-millimetres.
    Relative weights live on the fastener points and must be positive.
    Empty force and moment tuples mean a zero applied load, not missing data.
    """

    fasteners: tuple[FastenerPoint, ...]
    forces: tuple[PlanarForce, ...] = ()
    free_moments: tuple[FreeMoment, ...] = ()

    def __post_init__(self) -> None:
        fasteners = _require_tuple_of(self.fasteners, FastenerPoint, "fasteners")
        forces = _require_tuple_of(self.forces, PlanarForce, "forces")
        free_moments = _require_tuple_of(
            self.free_moments,
            FreeMoment,
            "free_moments",
        )
        if len(fasteners) == 0:
            raise InvalidRigidGroupError(
                "EMPTY_GROUP",
                "A rigid planar group must contain at least one fastener point.",
            )
        seen: set[str] = set()
        for point in fasteners:
            if point.fastener_id in seen:
                raise InvalidRigidGroupError(
                    "DUPLICATE_FASTENER_ID",
                    f"fastener_id {point.fastener_id!r} is duplicated; "
                    "identities must be unique.",
                )
            seen.add(point.fastener_id)
        object.__setattr__(self, "fasteners", fasteners)
        object.__setattr__(self, "forces", forces)
        object.__setattr__(self, "free_moments", free_moments)


def solve_rigid_planar_group(request: RigidPlanarGroupInput) -> RigidPlanarGroupResult:
    """Distribute planar loads over a rigid fastener group with relative weights.

    Sign convention
    ---------------
    Right-handed frame: the joint plane is x-y and +z points out of that
    plane. Positive ``Mz`` rotates counterclockwise when looking along +z.
    The angle of a force is measured from +x toward +y. Reported fastener
    forces are the forces transferred from the reference member into the
    joint; their resultant equals the applied in-plane load.

    Canonical units
    ---------------
    Newtons (N), millimetres (mm) and newton-millimetres (N·mm). Display
    unit conversion is not this solver's responsibility.

    Equations
    ---------
    External reduction about the origin O::

        Fx   = Σ fx_a
        Fy   = Σ fy_a
        Mz,O = Σ (x_a fy_a - y_a fx_a) + Σ mz_a

    Weighted centroid, offsets and polar weight moment::

        W    = Σ w_i
        x_C  = Σ (w_i x_i) / W
        y_C  = Σ (w_i y_i) / W
        X_i  = x_i - x_C
        Y_i  = y_i - y_C
        J_w  = Σ w_i (X_i² + Y_i²)
        Mz,C = Mz,O - x_C Fy + y_C Fx

    Closed-form fastener forces, direct plus moment, added as vectors
    before the magnitude::

        Qx,i = (w_i / W) Fx - (w_i / J_w) Mz,C Y_i
        Qy,i = (w_i / W) Fy + (w_i / J_w) Mz,C X_i
        Q_i  = hypot(Qx,i, Qy,i)

    This is the explicit R0 formula. It is not a matrix inverse and not a
    general linear solver.

    Limits of validity
    ------------------
    Connected parts are rigid in plane. Fasteners are isotropic and differ
    only by a positive relative weight ``w_i``. The model does not produce
    physical displacements, does not assign a connector stiffness in N/mm,
    and does not treat clearance, slip, post-separation contact, plate
    bending or longitudinal shear lag.

    A single fastener, or several fasteners at the identical location, can
    carry a force whose line of action passes through that location
    (``J_w = 0`` and ``Mz,C = 0``). A nonzero moment about that location is
    a loaded mechanism and is rejected. Two or more distinct locations with
    ``J_w > 0`` are stable, including collinear layouts. All values must be
    finite; identities must be unique and non-empty; every weight must be
    strictly positive.

    Equilibrium residuals are always returned. Residual scales follow
    ``docs/VALIDACE_A_PLAN.md`` section 6 and are never used to patch the
    fastener forces.

    Sources
    -------
    NASA RP-1228, Barrett, R. T., *Fastener Design Manual*, 1990, printed
    page 17 (equal-fastener eccentric group: primary/direct shear plus
    secondary/moment shear, combined as a vector). Weighted
    generalization, sign convention and special cases:
    ``docs/FYZIKA_A_METODY.md``, sections 2-3, revision 0.1.
    """

    if not isinstance(request, RigidPlanarGroupInput):
        raise InvalidRigidGroupError(
            "INVALID_REQUEST_TYPE",
            "request must be a RigidPlanarGroupInput instance.",
        )

    fasteners = request.fasteners
    total_weight = math.fsum(point.weight for point in fasteners)
    first_point = fasteners[0]
    all_points_coincident = all(
        point.x_mm == first_point.x_mm and point.y_mm == first_point.y_mm
        for point in fasteners[1:]
    )
    if all_points_coincident:
        # Preserve the exact input location. A weighted average of identical,
        # very large floats can round away from that location and invent J_w.
        centroid_x_mm = first_point.x_mm
        centroid_y_mm = first_point.y_mm
        offsets = tuple((0.0, 0.0) for _point in fasteners)
        j_w_mm2 = 0.0
    else:
        centroid_x_mm = (
            math.fsum(point.weight * point.x_mm for point in fasteners) / total_weight
        )
        centroid_y_mm = (
            math.fsum(point.weight * point.y_mm for point in fasteners) / total_weight
        )
        offsets = tuple(
            (point.x_mm - centroid_x_mm, point.y_mm - centroid_y_mm)
            for point in fasteners
        )
        j_w_mm2 = math.fsum(
            point.weight * (offset_x * offset_x + offset_y * offset_y)
            for point, (offset_x, offset_y) in zip(fasteners, offsets, strict=True)
        )
    reduced_load = _reduce_applied_load(
        forces=request.forces,
        free_moments=request.free_moments,
        centroid_x_mm=centroid_x_mm,
        centroid_y_mm=centroid_y_mm,
    )
    if j_w_mm2 == 0.0 and reduced_load.mz_centroid_n_mm != 0.0:
        raise LoadedMechanismError(
            "LOADED_MECHANISM",
            "The fastener group cannot resist the applied moment about the "
            "weighted centroid because J_w is zero (a single location or "
            "coincident points). This is a loaded mechanism.",
        )

    fastener_results: list[FastenerForceResult] = []
    for point, (offset_x_mm, offset_y_mm) in zip(fasteners, offsets, strict=True):
        weight_ratio = point.weight / total_weight
        direct_qx_n = weight_ratio * reduced_load.fx_n
        direct_qy_n = weight_ratio * reduced_load.fy_n
        if j_w_mm2 == 0.0:
            moment_qx_n = 0.0
            moment_qy_n = 0.0
        else:
            moment_share = point.weight * reduced_load.mz_centroid_n_mm / j_w_mm2
            moment_qx_n = -moment_share * offset_y_mm
            moment_qy_n = moment_share * offset_x_mm
        qx_n = direct_qx_n + moment_qx_n
        qy_n = direct_qy_n + moment_qy_n
        fastener_results.append(
            FastenerForceResult(
                fastener_id=point.fastener_id,
                x_mm=point.x_mm,
                y_mm=point.y_mm,
                weight=point.weight,
                x_from_centroid_mm=offset_x_mm,
                y_from_centroid_mm=offset_y_mm,
                direct_qx_n=direct_qx_n,
                direct_qy_n=direct_qy_n,
                moment_qx_n=moment_qx_n,
                moment_qy_n=moment_qy_n,
                qx_n=qx_n,
                qy_n=qy_n,
                magnitude_n=math.hypot(qx_n, qy_n),
            )
        )

    fastener_tuple = tuple(fastener_results)
    residuals = _equilibrium_residuals(
        fasteners=fastener_tuple,
        forces=request.forces,
        free_moments=request.free_moments,
        reduced_load=reduced_load,
        offsets=offsets,
    )
    return RigidPlanarGroupResult(
        method_id=R0_METHOD_ID,
        method_revision=R0_METHOD_REVISION,
        fasteners=fastener_tuple,
        centroid_x_mm=centroid_x_mm,
        centroid_y_mm=centroid_y_mm,
        total_weight=total_weight,
        j_w_mm2=j_w_mm2,
        reduced_load=reduced_load,
        residuals=residuals,
    )


def _reduce_applied_load(
    *,
    forces: tuple[PlanarForce, ...],
    free_moments: tuple[FreeMoment, ...],
    centroid_x_mm: float,
    centroid_y_mm: float,
) -> ReducedPlanarLoad:
    fx_n = math.fsum(force.fx_n for force in forces)
    fy_n = math.fsum(force.fy_n for force in forces)
    mz_origin_n_mm = math.fsum(
        (
            *(force.x_mm * force.fy_n - force.y_mm * force.fx_n for force in forces),
            *(moment.mz_n_mm for moment in free_moments),
        )
    )
    # Sum arms about C directly. This is algebraically identical to
    # Mz,C = Mz,O - x_C*Fy + y_C*Fx, but avoids catastrophic cancellation
    # when the chosen model origin is far from the joint.
    mz_centroid_n_mm = math.fsum(
        (
            *(
                (force.x_mm - centroid_x_mm) * force.fy_n
                - (force.y_mm - centroid_y_mm) * force.fx_n
                for force in forces
            ),
            *(moment.mz_n_mm for moment in free_moments),
        )
    )
    return ReducedPlanarLoad(
        fx_n=fx_n,
        fy_n=fy_n,
        mz_origin_n_mm=mz_origin_n_mm,
        mz_centroid_n_mm=mz_centroid_n_mm,
    )


def _equilibrium_residuals(
    *,
    fasteners: tuple[FastenerForceResult, ...],
    forces: tuple[PlanarForce, ...],
    free_moments: tuple[FreeMoment, ...],
    reduced_load: ReducedPlanarLoad,
    offsets: tuple[tuple[float, float], ...],
) -> EquilibriumResiduals:
    sum_qx_n = math.fsum(item.qx_n for item in fasteners)
    sum_qy_n = math.fsum(item.qy_n for item in fasteners)
    force_residual_fx_n = sum_qx_n - reduced_load.fx_n
    force_residual_fy_n = sum_qy_n - reduced_load.fy_n
    moment_residual_origin_n_mm = (
        math.fsum(item.x_mm * item.qy_n - item.y_mm * item.qx_n for item in fasteners)
        - reduced_load.mz_origin_n_mm
    )
    moment_residual_centroid_n_mm = (
        math.fsum(
            item.x_from_centroid_mm * item.qy_n - item.y_from_centroid_mm * item.qx_n
            for item in fasteners
        )
        - reduced_load.mz_centroid_n_mm
    )

    max_radius_mm = max(
        math.hypot(offset_x, offset_y) for offset_x, offset_y in offsets
    )
    length_ref_mm = max(max_radius_mm, _LENGTH_RESIDUAL_FLOOR_MM)

    sum_applied_force_n = math.fsum(
        math.hypot(force.fx_n, force.fy_n) for force in forces
    )
    sum_transferred_n = math.fsum(item.magnitude_n for item in fasteners)
    force_scale_n = max(sum_applied_force_n, sum_transferred_n, _FORCE_RESIDUAL_REF_N)
    relative_force_residual = (
        math.hypot(force_residual_fx_n, force_residual_fy_n) / force_scale_n
    )

    sum_applied_moment_n_mm = math.fsum(
        (
            *(abs(force.x_mm * force.fy_n - force.y_mm * force.fx_n) for force in forces),
            *(abs(moment.mz_n_mm) for moment in free_moments),
        )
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
        moment_residual_centroid_n_mm=moment_residual_centroid_n_mm,
        relative_force_residual=relative_force_residual,
        relative_moment_residual=relative_moment_residual,
        force_scale_n=force_scale_n,
        moment_scale_n_mm=moment_scale_n_mm,
        length_ref_mm=length_ref_mm,
    )
