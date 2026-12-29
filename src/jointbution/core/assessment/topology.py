"""Immutable metal-joint topology. Plane count is a consequence of the stack.

These records name members, local stack layers, adjacent shear planes and
fastener identities. They do not compute reserve factors, match allowables
or feed elastic force distribution.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from jointbution.core.assessment._validation import (
    require_bool,
    require_enum,
    require_nonblank,
    require_positive_convertible_quantity,
    require_tuple_of,
    require_unique_ids,
)
from jointbution.core.assessment.enums import (
    NetSectionGeometry,
    NetSectionReductionSource,
    NetSectionTensionSource,
)
from jointbution.core.assessment.preload import (
    DEFAULT_PRELOADED_JOINT_SETTINGS,
    BoltPreloadDefinition,
    PreloadedJointSettings,
)
from jointbution.core.enums import FastenerKind, MaterialFamily
from jointbution.core.errors import InvalidAssessmentError, InvalidQuantityError
from jointbution.core.loads.axial import HeelAxisDefinition
from jointbution.core.quantities import Quantity


def _require_material_qualifiers(
    *,
    material_designation: object,
    product_form: object,
    condition: object,
    direction: object,
) -> tuple[str, str, str, str]:
    return (
        require_nonblank(
            material_designation,
            field="material_designation",
            code="INVALID_MATERIAL_DESIGNATION",
        ),
        require_nonblank(
            product_form,
            field="product_form",
            code="INVALID_PRODUCT_FORM",
        ),
        require_nonblank(
            condition,
            field="condition",
            code="INVALID_CONDITION",
        ),
        require_nonblank(
            direction,
            field="direction",
            code="INVALID_DIRECTION",
        ),
    )


@dataclass(frozen=True, slots=True)
class MemberDefinition:
    """A connected metal part. Composite families are outside this contract."""

    member_id: str
    material_family: MaterialFamily
    material_designation: str
    product_form: str
    condition: str
    direction: str

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "member_id",
            require_nonblank(self.member_id, field="member_id", code="INVALID_MEMBER_ID"),
        )
        require_enum(
            self.material_family,
            MaterialFamily,
            field="material_family",
            code="INVALID_MATERIAL_FAMILY",
        )
        designation, product_form, condition, direction = _require_material_qualifiers(
            material_designation=self.material_designation,
            product_form=self.product_form,
            condition=self.condition,
            direction=self.direction,
        )
        object.__setattr__(self, "material_designation", designation)
        object.__setattr__(self, "product_form", product_form)
        object.__setattr__(self, "condition", condition)
        object.__setattr__(self, "direction", direction)


@dataclass(frozen=True, slots=True)
class StackLayerDefinition:
    """Local thickness of one member in authored stack order."""

    layer_id: str
    member_id: str
    thickness: Quantity

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "layer_id",
            require_nonblank(self.layer_id, field="layer_id", code="INVALID_LAYER_ID"),
        )
        object.__setattr__(
            self,
            "member_id",
            require_nonblank(self.member_id, field="member_id", code="INVALID_MEMBER_ID"),
        )
        object.__setattr__(
            self,
            "thickness",
            require_positive_convertible_quantity(
                self.thickness,
                field="thickness",
                target_unit="mm",
                type_code="INVALID_THICKNESS",
                dimension_code="INVALID_THICKNESS_DIMENSION",
                non_positive_code="NON_POSITIVE_THICKNESS",
            ),
        )


@dataclass(frozen=True, slots=True)
class ShearPlaneDefinition:
    """Physical interface between two adjacent stack layers."""

    shear_plane_id: str
    first_layer_id: str
    second_layer_id: str

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "shear_plane_id",
            require_nonblank(
                self.shear_plane_id,
                field="shear_plane_id",
                code="INVALID_SHEAR_PLANE_ID",
            ),
        )
        object.__setattr__(
            self,
            "first_layer_id",
            require_nonblank(
                self.first_layer_id,
                field="first_layer_id",
                code="INVALID_FIRST_LAYER_ID",
            ),
        )
        object.__setattr__(
            self,
            "second_layer_id",
            require_nonblank(
                self.second_layer_id,
                field="second_layer_id",
                code="INVALID_SECOND_LAYER_ID",
            ),
        )
        if self.first_layer_id == self.second_layer_id:
            raise InvalidAssessmentError(
                "SHEAR_PLANE_SAME_LAYER",
                "first_layer_id and second_layer_id must identify two distinct layers.",
            )


def _require_thread_minor_area(
    value: object,
    *,
    kind: FastenerKind,
    diameter: Quantity,
) -> Quantity | None:
    """Accept an authored A_m or None. Never derive the area.

    NASA-STD-5020B §4.4.1 Eq. 13 uses the minimum minor-diameter area when
    the thread lies in the shear plane. This record only stores that area.
    A minor-diameter section is the area inside the thread roots, so it
    cannot reach the full shank cross-section π d²/4. Equality is an input
    error, not a limiting case of the shank.
    """

    if value is None:
        return None
    if not isinstance(value, Quantity):
        raise InvalidAssessmentError(
            "INVALID_THREAD_MINOR_AREA",
            "thread_minor_area must be a Quantity or None; it is never derived "
            "from diameter, thread designation, kind or legacy data.",
        )
    try:
        area_mm2 = value.convert_to("mm**2")
    except InvalidQuantityError as exc:
        raise InvalidAssessmentError(
            "INVALID_THREAD_AREA_DIMENSION",
            "thread_minor_area must be finite and convertible to mm**2.",
        ) from exc
    if area_mm2.value <= 0.0:
        raise InvalidAssessmentError(
            "NON_POSITIVE_THREAD_MINOR_AREA",
            "thread_minor_area must be strictly positive; zero is not missing.",
        )
    if kind is FastenerKind.RIVET:
        raise InvalidAssessmentError(
            "THREAD_AREA_ON_RIVET",
            "a rivet cannot state a thread minor-diameter area; "
            "this product has no threaded rivet family.",
        )
    diameter_mm = diameter.convert_to("mm").value
    shank_area_mm2 = math.pi * diameter_mm * diameter_mm / 4.0
    if not area_mm2.value < shank_area_mm2:
        raise InvalidAssessmentError(
            "THREAD_AREA_NOT_BELOW_SHANK_AREA",
            "thread_minor_area in mm**2 must be strictly smaller than the "
            "shank area pi*d^2/4 computed from diameter in mm.",
        )
    return value


@dataclass(frozen=True, slots=True)
class FastenerShearPlane:
    """Whether one declared plane crosses thread for one fastener."""

    shear_plane_id: str
    thread_in_shear_plane: bool

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "shear_plane_id",
            require_nonblank(
                self.shear_plane_id,
                field="shear_plane_id",
                code="INVALID_SHEAR_PLANE_ID",
            ),
        )
        object.__setattr__(
            self,
            "thread_in_shear_plane",
            require_bool(self.thread_in_shear_plane, field="thread_in_shear_plane"),
        )


def _require_optional_finite_convertible_quantity(
    value: object,
    *,
    field: str,
    target_unit: str,
    type_code: str,
    dimension_code: str,
) -> Quantity | None:
    """Accept None or a finite Quantity convertible to ``target_unit``.

    The stored Quantity is not rewritten. A separate dimension code follows
    ``require_positive_convertible_quantity``.
    """

    if value is None:
        return None
    if not isinstance(value, Quantity):
        raise InvalidAssessmentError(
            type_code,
            f"{field} must be a Quantity or None, not {type(value).__name__}.",
        )
    try:
        converted = value.convert_to(target_unit)
    except InvalidQuantityError as exc:
        raise InvalidAssessmentError(
            dimension_code,
            f"{field} must be finite and convertible to {target_unit}.",
        ) from exc
    if not math.isfinite(converted.value):
        raise InvalidAssessmentError(
            type_code,
            f"{field} must be a finite Quantity convertible to {target_unit}.",
        )
    return value


def _require_optional_non_negative_convertible_quantity(
    value: object,
    *,
    field: str,
    target_unit: str,
    type_code: str,
    dimension_code: str,
) -> Quantity | None:
    """Accept None or a finite Quantity convertible to ``target_unit`` and >= 0.

    Zero is an authored zero, not missing. The stored Quantity is not rewritten.
    """

    quantity = _require_optional_finite_convertible_quantity(
        value,
        field=field,
        target_unit=target_unit,
        type_code=type_code,
        dimension_code=dimension_code,
    )
    if quantity is None:
        return None
    if quantity.convert_to(target_unit).value < 0.0:
        raise InvalidAssessmentError(
            type_code,
            f"{field} must be greater than or equal to zero after conversion "
            f"to {target_unit}.",
        )
    return quantity


def _require_net_section_field_presence(
    value: object,
    *,
    field: str,
    required: bool,
) -> None:
    if required:
        if value is None:
            raise InvalidAssessmentError(
                f"MISSING_NET_SECTION_{field.upper()}",
                f"{field} is required for this net-section mode.",
            )
        return
    if value is not None:
        raise InvalidAssessmentError(
            "NET_SECTION_FIELD_NOT_APPLICABLE",
            f"{field} must be omitted for this net-section mode.",
        )


@dataclass(frozen=True, slots=True)
class FastenerEdgeDistance:
    """Minimum distance from the hole centre to the part edge, for one layer.

    The author states the distance. Optional ``edge_normal_angle`` is the
    outward normal of the nearest part edge in the joint X-Y plane, measured
    from +X counter-clockwise. Owner decision of 2026-10-27. This record
    does not look up a bearing allowable, interpolate e/D, project a force
    or compute a bearing stress. A missing angle is incomplete later; the
    whole bearing force is then assumed towards the edge.
    """

    layer_id: str
    edge_distance: Quantity
    edge_normal_angle: Quantity | None = None

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "layer_id",
            require_nonblank(self.layer_id, field="layer_id", code="INVALID_LAYER_ID"),
        )
        object.__setattr__(
            self,
            "edge_distance",
            require_positive_convertible_quantity(
                self.edge_distance,
                field="edge_distance",
                target_unit="mm",
                type_code="INVALID_EDGE_DISTANCE",
                dimension_code="INVALID_EDGE_DISTANCE_DIMENSION",
                non_positive_code="NON_POSITIVE_EDGE_DISTANCE",
            ),
        )
        object.__setattr__(
            self,
            "edge_normal_angle",
            _require_optional_finite_convertible_quantity(
                self.edge_normal_angle,
                field="edge_normal_angle",
                target_unit="deg",
                type_code="INVALID_EDGE_NORMAL_ANGLE",
                dimension_code="INVALID_EDGE_NORMAL_ANGLE_DIMENSION",
            ),
        )


@dataclass(frozen=True, slots=True)
class NetSectionDefinition:
    """Authored net-section geometry, tension source and ``K_R`` for one layer.

    Owner decision of 2026-10-27. ECSS-E-HB-32-23A Rev.1 §9.3.3 and
    Figure 9-16. This record stores the author's inputs. It does not search
    staggered paths, look up ``K_R`` or compute a reserve factor. A layer
    without a record is incomplete later; it is not filled with a default.
    An authored tension may be absent here when the load cases state it.
    Stored Quantities keep their authored unit.
    """

    layer_id: str
    geometry: NetSectionGeometry
    tension_source: NetSectionTensionSource
    reduction_source: NetSectionReductionSource
    gross_width: Quantity | None = None
    holes_in_row: int | None = None
    net_area: Quantity | None = None
    tension_direction_angle: Quantity | None = None
    tension_load: Quantity | None = None
    reduction_factor: float | None = None

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "layer_id",
            require_nonblank(self.layer_id, field="layer_id", code="INVALID_LAYER_ID"),
        )
        require_enum(
            self.geometry,
            NetSectionGeometry,
            field="geometry",
            code="INVALID_NET_SECTION_GEOMETRY",
        )
        require_enum(
            self.tension_source,
            NetSectionTensionSource,
            field="tension_source",
            code="INVALID_NET_SECTION_TENSION_SOURCE",
        )
        require_enum(
            self.reduction_source,
            NetSectionReductionSource,
            field="reduction_source",
            code="INVALID_NET_SECTION_REDUCTION_SOURCE",
        )
        if self.geometry is NetSectionGeometry.STRAIGHT_ROW:
            _require_net_section_field_presence(
                self.gross_width, field="gross_width", required=True
            )
            _require_net_section_field_presence(
                self.holes_in_row, field="holes_in_row", required=True
            )
            _require_net_section_field_presence(
                self.net_area, field="net_area", required=False
            )
            _require_net_section_field_presence(
                self.tension_direction_angle,
                field="tension_direction_angle",
                required=False,
            )
        elif self.geometry is NetSectionGeometry.STAGGERED_PATHS:
            _require_net_section_field_presence(
                self.gross_width, field="gross_width", required=True
            )
            _require_net_section_field_presence(
                self.holes_in_row, field="holes_in_row", required=False
            )
            _require_net_section_field_presence(
                self.net_area, field="net_area", required=False
            )
            _require_net_section_field_presence(
                self.tension_direction_angle,
                field="tension_direction_angle",
                required=True,
            )
        else:
            _require_net_section_field_presence(
                self.holes_in_row, field="holes_in_row", required=False
            )
            _require_net_section_field_presence(
                self.net_area, field="net_area", required=True
            )
            _require_net_section_field_presence(
                self.tension_direction_angle,
                field="tension_direction_angle",
                required=False,
            )
        if self.tension_source is not NetSectionTensionSource.AUTHORED:
            _require_net_section_field_presence(
                self.tension_load, field="tension_load", required=False
            )
        _require_net_section_field_presence(
            self.reduction_factor,
            field="reduction_factor",
            required=self.reduction_source is NetSectionReductionSource.AUTHORED,
        )
        if self.gross_width is not None:
            object.__setattr__(
                self,
                "gross_width",
                require_positive_convertible_quantity(
                    self.gross_width,
                    field="gross_width",
                    target_unit="mm",
                    type_code="INVALID_NET_SECTION_WIDTH",
                    dimension_code="INVALID_NET_SECTION_WIDTH_DIMENSION",
                    non_positive_code="INVALID_NET_SECTION_WIDTH",
                ),
            )
        if self.holes_in_row is not None:
            if isinstance(self.holes_in_row, bool) or not isinstance(self.holes_in_row, int):
                raise InvalidAssessmentError(
                    "INVALID_HOLES_IN_ROW",
                    "holes_in_row must be an int greater than or equal to 1; "
                    "bool is not an int.",
                )
            if self.holes_in_row < 1:
                raise InvalidAssessmentError(
                    "INVALID_HOLES_IN_ROW",
                    "holes_in_row must be an int greater than or equal to 1.",
                )
        if self.net_area is not None:
            object.__setattr__(
                self,
                "net_area",
                require_positive_convertible_quantity(
                    self.net_area,
                    field="net_area",
                    target_unit="mm**2",
                    type_code="INVALID_NET_AREA",
                    dimension_code="INVALID_NET_AREA_DIMENSION",
                    non_positive_code="INVALID_NET_AREA",
                ),
            )
        object.__setattr__(
            self,
            "tension_direction_angle",
            _require_optional_finite_convertible_quantity(
                self.tension_direction_angle,
                field="tension_direction_angle",
                target_unit="deg",
                type_code="INVALID_TENSION_DIRECTION_ANGLE",
                dimension_code="INVALID_TENSION_DIRECTION_ANGLE_DIMENSION",
            ),
        )
        object.__setattr__(
            self,
            "tension_load",
            _require_optional_non_negative_convertible_quantity(
                self.tension_load,
                field="tension_load",
                target_unit="N",
                type_code="INVALID_NET_SECTION_TENSION",
                dimension_code="INVALID_NET_SECTION_TENSION_DIMENSION",
            ),
        )
        if self.reduction_factor is not None:
            factor = self.reduction_factor
            if isinstance(factor, bool) or not isinstance(factor, float):
                raise InvalidAssessmentError(
                    "INVALID_REDUCTION_FACTOR",
                    "reduction_factor must be a finite float K_R with "
                    "0 < K_R <= 1; bool and int are rejected.",
                )
            if not math.isfinite(factor) or not 0.0 < factor <= 1.0:
                raise InvalidAssessmentError(
                    "INVALID_REDUCTION_FACTOR",
                    "reduction_factor must be a finite float K_R with 0 < K_R <= 1.",
                )


def _checked_hole_diameter_mm(value: Quantity | None, diameter_mm: float) -> float:
    """Hole diameter in mm, or the fastener diameter when it is not stated.

    The fallback serves only the geometric edge check. Net section never
    uses it. A hole below the nominal diameter would credit material the
    fastener occupies; an interference fit is entered as the nominal size.
    """

    if value is None:
        return diameter_mm
    require_positive_convertible_quantity(
        value,
        field="hole_diameter",
        target_unit="mm",
        type_code="INVALID_HOLE_DIAMETER",
        dimension_code="INVALID_HOLE_DIAMETER_DIMENSION",
        non_positive_code="NON_POSITIVE_HOLE_DIAMETER",
    )
    hole_mm = value.convert_to("mm").value
    if hole_mm < diameter_mm:
        raise InvalidAssessmentError(
            "HOLE_SMALLER_THAN_FASTENER",
            "hole_diameter must not be smaller than the nominal fastener diameter.",
        )
    return hole_mm


def _check_tension_inputs(
    kind: FastenerKind,
    tensile_area: Quantity | None,
    preload_max: Quantity | None,
    load_fraction: float | None,
    diameter_mm: float,
) -> None:
    """Validate A_t, P_p-max and n*phi without deriving any of them."""

    stated = any(item is not None for item in (tensile_area, preload_max, load_fraction))
    if kind is FastenerKind.RIVET and stated:
        raise InvalidAssessmentError(
            "TENSION_INPUT_ON_RIVET",
            "a rivet cannot state a thread tensile area, preload or load fraction.",
        )
    if tensile_area is not None:
        require_positive_convertible_quantity(
            tensile_area,
            field="thread_tensile_area",
            target_unit="mm**2",
            type_code="INVALID_THREAD_TENSILE_AREA",
            dimension_code="INVALID_THREAD_TENSILE_AREA_DIMENSION",
            non_positive_code="NON_POSITIVE_THREAD_TENSILE_AREA",
        )
        shank_mm2 = math.pi * diameter_mm * diameter_mm / 4.0
        if not tensile_area.convert_to("mm**2").value < shank_mm2:
            raise InvalidAssessmentError(
                "THREAD_TENSILE_AREA_NOT_BELOW_SHANK_AREA",
                "thread_tensile_area must be smaller than the nominal area pi*d^2/4.",
            )
    if preload_max is not None:
        if not isinstance(preload_max, Quantity):
            raise InvalidAssessmentError(
                "INVALID_PRELOAD",
                "preload_max must be a Quantity or None.",
            )
        try:
            preload_n = preload_max.convert_to("N").value
        except InvalidQuantityError as exc:
            raise InvalidAssessmentError(
                "INVALID_PRELOAD_DIMENSION",
                "preload_max must be finite and convertible to N.",
            ) from exc
        if preload_n < 0.0:
            raise InvalidAssessmentError(
                "NEGATIVE_PRELOAD",
                "preload_max must not be negative; zero states no preload.",
            )
    if load_fraction is not None and (
        type(load_fraction) is not float or not 0.0 < load_fraction < 1.0
    ):
        raise InvalidAssessmentError(
            "INVALID_JOINT_LOAD_FRACTION",
            "joint_load_fraction must be a float with 0 < n*phi < 1.",
        )


def _check_preload_block(fastener: FastenerAssessmentDefinition, diameter_mm: float) -> None:
    """A preload block fits the bolt it belongs to and is the only preload."""

    preload = fastener.preload
    if preload is None:
        return
    if not isinstance(preload, BoltPreloadDefinition):
        raise InvalidAssessmentError(
            "INVALID_PRELOAD", "preload must be a BoltPreloadDefinition or None."
        )
    if fastener.kind is FastenerKind.RIVET:
        raise InvalidAssessmentError(
            "TENSION_INPUT_ON_RIVET", "a rivet cannot state a tightening preload."
        )
    if fastener.preload_max is not None:
        raise InvalidAssessmentError(
            "PRELOAD_STATED_TWICE",
            "state either preload_max or the preload block, not both.",
        )
    # Catches a value typed into the wrong field or in the wrong unit.
    for field, value in (
        ("pitch_diameter", preload.pitch_diameter),
        ("thread_pitch", preload.thread_pitch),
    ):
        if value is not None and not value.convert_to("mm").value < diameter_mm:
            raise InvalidAssessmentError(
                "PRELOAD_GEOMETRY_MISMATCH",
                f"{field} must be smaller than the fastener diameter.",
            )
    head = preload.under_head_diameter
    if head is not None and not head.convert_to("mm").value > diameter_mm:
        raise InvalidAssessmentError(
            "PRELOAD_GEOMETRY_MISMATCH",
            "under_head_diameter must be greater than the fastener diameter.",
        )


@dataclass(frozen=True, slots=True)
class FastenerAssessmentDefinition:
    """Fastener family, material, diameter, optional A_m and per-plane thread location.

    ``thread_minor_area`` is the authored minimum minor-diameter area.
    ``None`` means the author did not state it. The value is never derived
    from the nominal diameter, a thread designation, the fastener kind or
    legacy data. A stud or bolt may carry an area even when no shear plane
    crosses the thread. A plane marked as crossing the thread may omit the
    area; a later strength method reports that incompleteness.
    ``edge_distances`` are authored hole-centre-to-edge distances. A missing
    layer is incomplete later; it is not filled with a default.
    ``hole_diameter`` is the hole the net section loses, never assumed equal
    to the fastener. ``thread_tensile_area`` is A_t for ``Ftu * A_t``.
    ``preload_max`` is P_p-max of NASA-STD-5020B Eq. 1; zero states a joint
    without preload and ``None`` is unknown. ``joint_load_fraction`` is the
    product n*phi of Eq. 8 and 9. ``preload`` states how the bolt is tightened
    and what it loses; it replaces ``preload_max`` and opens the checks of a
    preloaded joint. This record does not compute a load,
    allowable, reserve factor or verdict.
    """

    fastener_id: str
    kind: FastenerKind
    material_family: MaterialFamily
    material_designation: str
    product_form: str
    condition: str
    direction: str
    diameter: Quantity
    shear_planes: tuple[FastenerShearPlane, ...]
    thread_minor_area: Quantity | None = None
    edge_distances: tuple[FastenerEdgeDistance, ...] = ()
    hole_diameter: Quantity | None = None
    thread_tensile_area: Quantity | None = None
    preload_max: Quantity | None = None
    joint_load_fraction: float | None = None
    preload: BoltPreloadDefinition | None = None

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "fastener_id",
            require_nonblank(
                self.fastener_id,
                field="fastener_id",
                code="INVALID_FASTENER_ID",
            ),
        )
        kind = require_enum(
            self.kind,
            FastenerKind,
            field="kind",
            code="INVALID_FASTENER_KIND",
        )
        require_enum(
            self.material_family,
            MaterialFamily,
            field="material_family",
            code="INVALID_MATERIAL_FAMILY",
        )
        designation, product_form, condition, direction = _require_material_qualifiers(
            material_designation=self.material_designation,
            product_form=self.product_form,
            condition=self.condition,
            direction=self.direction,
        )
        object.__setattr__(self, "material_designation", designation)
        object.__setattr__(self, "product_form", product_form)
        object.__setattr__(self, "condition", condition)
        object.__setattr__(self, "direction", direction)
        object.__setattr__(
            self,
            "diameter",
            require_positive_convertible_quantity(
                self.diameter,
                field="diameter",
                target_unit="mm",
                type_code="INVALID_DIAMETER",
                dimension_code="INVALID_DIAMETER_DIMENSION",
                non_positive_code="NON_POSITIVE_DIAMETER",
            ),
        )
        planes = require_tuple_of(
            self.shear_planes,
            FastenerShearPlane,
            field="shear_planes",
            type_code="INVALID_FASTENER_SHEAR_PLANES",
        )
        object.__setattr__(self, "shear_planes", planes)
        require_unique_ids(
            tuple(item.shear_plane_id for item in planes),
            field="shear_planes",
            duplicate_code="DUPLICATE_SHEAR_PLANE_ID",
        )
        # This product has no threaded rivet family; thread location would
        # otherwise silently select a shank area that does not exist.
        if kind is FastenerKind.RIVET and any(item.thread_in_shear_plane for item in planes):
            raise InvalidAssessmentError(
                "THREADED_RIVET_FORBIDDEN",
                "a rivet must have thread_in_shear_plane False on every plane.",
            )
        object.__setattr__(
            self,
            "thread_minor_area",
            _require_thread_minor_area(
                self.thread_minor_area,
                kind=kind,
                diameter=self.diameter,
            ),
        )
        edge_distances = require_tuple_of(
            self.edge_distances,
            FastenerEdgeDistance,
            field="edge_distances",
            type_code="INVALID_EDGE_DISTANCES",
        )
        object.__setattr__(self, "edge_distances", edge_distances)
        require_unique_ids(
            tuple(item.layer_id for item in edge_distances),
            field="edge_distances",
            duplicate_code="DUPLICATE_EDGE_DISTANCE_LAYER",
        )
        # The hole edge meets the part edge when e equals the radius.
        # A later bearing check needs the hole to lie inside the part.
        diameter_mm = self.diameter.convert_to("mm").value
        hole_mm = _checked_hole_diameter_mm(self.hole_diameter, diameter_mm)
        _check_tension_inputs(
            kind,
            self.thread_tensile_area,
            self.preload_max,
            self.joint_load_fraction,
            diameter_mm,
        )
        _check_preload_block(self, diameter_mm)
        radius_mm = hole_mm / 2.0
        for item in edge_distances:
            distance_mm = item.edge_distance.convert_to("mm").value
            if not distance_mm > radius_mm:
                raise InvalidAssessmentError(
                    "EDGE_DISTANCE_NOT_BEYOND_HOLE",
                    f"edge distance of fastener {self.fastener_id!r} at layer "
                    f"{item.layer_id!r} must be strictly greater than half the "
                    "hole or fastener diameter after conversion to mm; the hole edge "
                    "would otherwise meet or cut the part edge.",
                )


@dataclass(frozen=True, slots=True)
class MetalJointAssessmentInput:
    """Explicit stack topology. Adjacent layer pairs are the shear planes."""

    members: tuple[MemberDefinition, ...]
    stack_layers: tuple[StackLayerDefinition, ...]
    shear_planes: tuple[ShearPlaneDefinition, ...]
    fasteners: tuple[FastenerAssessmentDefinition, ...]
    design_temperature: Quantity | None
    net_sections: tuple[NetSectionDefinition, ...] = ()
    heel_axes: tuple[HeelAxisDefinition, ...] = ()
    preloaded_joint: PreloadedJointSettings = DEFAULT_PRELOADED_JOINT_SETTINGS

    def __post_init__(self) -> None:
        if not isinstance(self.preloaded_joint, PreloadedJointSettings):
            raise InvalidAssessmentError(
                "INVALID_PRELOADED_JOINT_SETTING",
                "preloaded_joint must be a PreloadedJointSettings.",
            )
        members = require_tuple_of(
            self.members,
            MemberDefinition,
            field="members",
            type_code="INVALID_MEMBERS",
        )
        object.__setattr__(self, "members", members)
        require_unique_ids(
            tuple(item.member_id for item in members),
            field="members",
            duplicate_code="DUPLICATE_MEMBER_ID",
        )

        layers = require_tuple_of(
            self.stack_layers,
            StackLayerDefinition,
            field="stack_layers",
            type_code="INVALID_STACK_LAYERS",
        )
        object.__setattr__(self, "stack_layers", layers)
        require_unique_ids(
            tuple(item.layer_id for item in layers),
            field="stack_layers",
            duplicate_code="DUPLICATE_LAYER_ID",
        )
        if len(layers) < 2:
            raise InvalidAssessmentError(
                "INSUFFICIENT_STACK_LAYERS",
                "stack_layers must contain at least two layers.",
            )

        declared_members = {item.member_id: item for item in members}
        for layer in layers:
            if layer.member_id not in declared_members:
                raise InvalidAssessmentError(
                    "UNKNOWN_LAYER_MEMBER",
                    f"stack layer {layer.layer_id!r} references undeclared "
                    f"member {layer.member_id!r}.",
                )
        used_member_ids = {layer.member_id for layer in layers}
        unused = tuple(
            item.member_id for item in members if item.member_id not in used_member_ids
        )
        if unused:
            raise InvalidAssessmentError(
                "UNUSED_MEMBER",
                f"declared member {unused[0]!r} is not used by any stack layer.",
            )
        if len(used_member_ids) < 2:
            raise InvalidAssessmentError(
                "INSUFFICIENT_MEMBERS",
                "stack_layers must belong to at least two distinct declared members.",
            )

        planes = require_tuple_of(
            self.shear_planes,
            ShearPlaneDefinition,
            field="shear_planes",
            type_code="INVALID_SHEAR_PLANES",
        )
        object.__setattr__(self, "shear_planes", planes)
        require_unique_ids(
            tuple(item.shear_plane_id for item in planes),
            field="shear_planes",
            duplicate_code="DUPLICATE_SHEAR_PLANE_ID",
        )
        if not planes:
            raise InvalidAssessmentError(
                "INSUFFICIENT_SHEAR_PLANES",
                "shear_planes must contain at least one plane.",
            )
        # Adjacent interfaces in authored stack order are the physical planes.
        # A scalar plane count cannot name which layers meet or in which sense.
        expected_pairs = tuple(
            (layers[index].layer_id, layers[index + 1].layer_id)
            for index in range(len(layers) - 1)
        )
        actual_pairs = tuple(
            (plane.first_layer_id, plane.second_layer_id) for plane in planes
        )
        if actual_pairs != expected_pairs:
            raise InvalidAssessmentError(
                "SHEAR_PLANE_STACK_MISMATCH",
                "shear_planes must list each adjacent stack-layer pair exactly "
                "once in stack order and orientation.",
            )

        fasteners = require_tuple_of(
            self.fasteners,
            FastenerAssessmentDefinition,
            field="fasteners",
            type_code="INVALID_FASTENERS",
        )
        object.__setattr__(self, "fasteners", fasteners)
        require_unique_ids(
            tuple(item.fastener_id for item in fasteners),
            field="fasteners",
            duplicate_code="DUPLICATE_FASTENER_ID",
        )
        if not fasteners:
            raise InvalidAssessmentError(
                "INSUFFICIENT_FASTENERS",
                "fasteners must contain at least one fastener.",
            )
        declared_plane_ids = tuple(plane.shear_plane_id for plane in planes)
        for fastener in fasteners:
            actual_ids = tuple(item.shear_plane_id for item in fastener.shear_planes)
            if actual_ids != declared_plane_ids:
                raise InvalidAssessmentError(
                    "FASTENER_SHEAR_PLANE_MISMATCH",
                    f"fastener {fastener.fastener_id!r} must enumerate each "
                    "declared shear plane exactly once in stack order.",
                )
        declared_layer_ids = {layer.layer_id for layer in layers}
        for fastener in fasteners:
            for edge in fastener.edge_distances:
                if edge.layer_id not in declared_layer_ids:
                    raise InvalidAssessmentError(
                        "UNKNOWN_EDGE_DISTANCE_LAYER",
                        f"fastener {fastener.fastener_id!r} edge distance "
                        f"references undeclared stack layer {edge.layer_id!r}.",
                    )

        if self.design_temperature is not None:
            object.__setattr__(
                self,
                "design_temperature",
                require_positive_convertible_quantity(
                    self.design_temperature,
                    field="design_temperature",
                    target_unit="K",
                    type_code="INVALID_DESIGN_TEMPERATURE",
                    dimension_code="INVALID_TEMPERATURE_DIMENSION",
                    non_positive_code="NON_POSITIVE_TEMPERATURE",
                ),
            )

        net_sections = require_tuple_of(
            self.net_sections,
            NetSectionDefinition,
            field="net_sections",
            type_code="INVALID_NET_SECTIONS",
        )
        object.__setattr__(self, "net_sections", net_sections)
        require_unique_ids(
            tuple(item.layer_id for item in net_sections),
            field="net_sections",
            duplicate_code="DUPLICATE_NET_SECTION_LAYER",
        )
        layer_by_id = {layer.layer_id: layer for layer in layers}
        max_diameter_mm: float | None = None
        if fasteners:
            max_diameter_mm = max(
                (item.hole_diameter or item.diameter).convert_to("mm").value
                for item in fasteners
            )
        heel_axes = require_tuple_of(
            self.heel_axes,
            HeelAxisDefinition,
            field="heel_axes",
            type_code="INVALID_HEEL_AXES",
        )
        require_unique_ids(
            tuple(item.axis_id for item in heel_axes),
            field="heel_axes",
            duplicate_code="DUPLICATE_HEEL_AXIS_ID",
        )
        for item in net_sections:
            if item.layer_id not in layer_by_id:
                raise InvalidAssessmentError(
                    "UNKNOWN_NET_SECTION_LAYER",
                    f"net section references undeclared stack layer {item.layer_id!r}.",
                )
            if item.geometry is NetSectionGeometry.AUTHORED_NET_AREA:
                gross_width = item.gross_width
                net_area = item.net_area
                if gross_width is not None and net_area is not None:
                    width_mm = gross_width.convert_to("mm").value
                    thickness_mm = layer_by_id[item.layer_id].thickness.convert_to("mm").value
                    area_mm2 = net_area.convert_to("mm**2").value
                    if not area_mm2 < width_mm * thickness_mm:
                        raise InvalidAssessmentError(
                            "NET_AREA_NOT_BELOW_GROSS",
                            "net_area in mm**2 must be strictly smaller than "
                            "gross_width times the layer thickness in mm**2.",
                        )
            if item.geometry is NetSectionGeometry.STRAIGHT_ROW and max_diameter_mm is not None:
                gross_width = item.gross_width
                holes_in_row = item.holes_in_row
                if gross_width is not None and holes_in_row is not None:
                    width_mm = gross_width.convert_to("mm").value
                    if not holes_in_row * max_diameter_mm < width_mm:
                        raise InvalidAssessmentError(
                            "NET_SECTION_HOLES_EXCEED_WIDTH",
                            "holes_in_row times the largest hole diameter in mm "
                            "must be strictly smaller than gross_width in mm.",
                        )
