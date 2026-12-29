"""Deterministic UTF-8 JSON adapter for project files.

Schema 1 documents migrate missing ``scalar_stiffness`` to ``None``.
Schema 1 and 2 migrate to ``assessment_input=None``, empty snapshots and
the default assessment settings. Schema 3 keeps its envelope, verifies each
snapshot hash in schema-3 canonical form, then migrates basis text,
joint-configuration text, a null diameter range, a null edge-distance
ratio and the default settings. Schema 4 and 5 verify each snapshot hash
over the schema-4/5 applicability key set before ``edge_distance_ratio``
is migrated to ``None``. Schema 3 and 4 fastener records have no
``thread_minor_area`` key and migrate that area to ``None``. Schema 5
has ``thread_minor_area`` and no ``edge_distances``; that list migrates
to ``()``. Schemas 3, 4 and 5 reject ``edge_distance_ratio`` and
``edge_distances``. Schemas 1 through 6 migrate ``check_set`` to
``public_nasa_mil``. Schemas 4, 5 and 6 reject a stored ``check_set`` key.
Schemas 1 through 7 migrate ``shear_out_length_rule`` to
``edge_minus_radius``, ``edge_normal_angle`` to ``None`` and
``net_sections`` to ``()``. Schema 7 rejects those three keys. Schema 8
and earlier move non-empty ``analysis_input`` forces and free moments into
one load case ``LC1`` with an empty title and no temperature override.
Empty load lists stay empty and do not invent a case. Schema 8 with
``load_cases`` or ``load_combinations`` is ``UNKNOWN_FIELD``. Schema 9 and
earlier have no hole diameter, tensile area, preload, load fraction, heel
axes or axial load block, and schema 10 and earlier no section tension of a
load case. Those fields migrate to missing, never to a value.
The serializer always writes schema 12. Snapshot hashes for schema 6 and
later use the current allowable mapping. The domain layer never imports this
module. Envelope keys are written in a fixed order; numbers are emitted by
the standard JSON encoder; saves replace a same-directory temporary file
atomically.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping
from dataclasses import dataclass, replace
from enum import StrEnum
from pathlib import Path

from jointbution import __version__ as APPLICATION_VERSION
from jointbution.core.assessment import (
    AllowableApplicability,
    AllowableBasis,
    AllowableBasisMode,
    AllowableDefinition,
    AllowableProperty,
    AssessmentCheckSet,
    AssessmentSettings,
    AssessmentSource,
    EmbeddedAllowableSnapshot,
    FastenerAssessmentDefinition,
    FastenerEdgeDistance,
    FastenerShearPlane,
    JointConfiguration,
    MemberDefinition,
    MetalJointAssessmentInput,
    NetSectionDefinition,
    NetSectionGeometry,
    NetSectionReductionSource,
    NetSectionTensionSource,
    QuantityRange,
    ShearOutLengthRule,
    ShearPlaneDefinition,
    StackLayerDefinition,
    StatisticalBasis,
)
from jointbution.core.assessment.preload import (
    DEFAULT_PRELOADED_JOINT_SETTINGS,
    BoltPreloadDefinition,
    FayingSurface,
    PreloadedJointSettings,
    PreloadMethod,
    ScatterBasis,
)
from jointbution.core.assessment.settings import DEFAULT_ASSESSMENT_SETTINGS
from jointbution.core.definition import (
    FreeMomentDefinition,
    PlanarForceDefinition,
    RigidPlanarDefinition,
    RigidPlanarFastenerDefinition,
)
from jointbution.core.enums import FastenerKind, MaterialFamily, Provenance, UnitSystem
from jointbution.core.errors import DomainError
from jointbution.core.legacy import (
    LEGACY_NYT_FORMAT_ID,
    LEGACY_NYT_MAPPING_REVISION,
    LegacyNytFastenerRecord,
    LegacyNytForceRecord,
    LegacyNytSnapshot,
)
from jointbution.core.loads.axial import (
    FastenerTensionDefinition,
    HeelAxisDefinition,
    OutOfPlaneLoadDefinition,
)
from jointbution.core.loads.cases import (
    LoadCaseDefinition,
    LoadCombinationDefinition,
    LoadCombinationTerm,
    NetSectionTensionDefinition,
)
from jointbution.core.project import AnalysisSettings, Project, ProjectDocument
from jointbution.core.quantities import Quantity
from jointbution.io.atomic import write_bytes_atomically
from jointbution.io.errors import (
    InvalidEnvelopeError,
    InvalidTargetError,
    NytxJsonError,
    UnsupportedSchemaError,
)

FORMAT_ID = "jointbution.project"
SCHEMA_VERSION = 12
SCHEMA_VERSION_V1 = 1
SCHEMA_VERSION_V2 = 2
SCHEMA_VERSION_V3 = 3
SCHEMA_VERSION_V4 = 4
SCHEMA_VERSION_V5 = 5
SCHEMA_VERSION_V6 = 6
SCHEMA_VERSION_V7 = 7
SCHEMA_VERSION_V8 = 8
SCHEMA_VERSION_V9 = 9
SCHEMA_VERSION_V10 = 10
SCHEMA_VERSION_V11 = 11
_SUPPORTED_READ_SCHEMA_VERSIONS = frozenset(
    {
        SCHEMA_VERSION_V1,
        SCHEMA_VERSION_V2,
        SCHEMA_VERSION_V3,
        SCHEMA_VERSION_V4,
        SCHEMA_VERSION_V5,
        SCHEMA_VERSION_V6,
        SCHEMA_VERSION_V7,
        SCHEMA_VERSION_V8,
        SCHEMA_VERSION_V9,
        SCHEMA_VERSION_V10,
        SCHEMA_VERSION_V11,
        SCHEMA_VERSION,
    }
)
_LOWER_HEX = frozenset("0123456789abcdef")

ENVELOPE_KEYS_V1_V2 = (
    "format",
    "schema_version",
    "application_version",
    "project",
    "input_revision",
    "embedded_library_snapshots",
    "analysis_settings",
    "analysis_input",
    "legacy_import",
)
ENVELOPE_KEYS_V3 = (
    "format",
    "schema_version",
    "application_version",
    "project",
    "input_revision",
    "embedded_library_snapshots",
    "analysis_settings",
    "analysis_input",
    "assessment_input",
    "legacy_import",
)
ENVELOPE_KEYS_V4_V8 = (
    "format",
    "schema_version",
    "application_version",
    "project",
    "input_revision",
    "embedded_library_snapshots",
    "analysis_settings",
    "assessment_settings",
    "analysis_input",
    "assessment_input",
    "legacy_import",
)
ENVELOPE_KEYS = (
    "format",
    "schema_version",
    "application_version",
    "project",
    "input_revision",
    "embedded_library_snapshots",
    "analysis_settings",
    "assessment_settings",
    "analysis_input",
    "load_cases",
    "load_combinations",
    "assessment_input",
    "legacy_import",
)
LOAD_CASE_KEYS_V9 = (
    "case_id",
    "title",
    "forces",
    "free_moments",
    "design_temperature",
)
LOAD_CASE_KEYS_V10 = (*LOAD_CASE_KEYS_V9, "fastener_tensions", "out_of_plane")
LOAD_CASE_KEYS = (*LOAD_CASE_KEYS_V10, "net_section_tensions")
NET_SECTION_TENSION_KEYS = ("layer_id", "tension")
FASTENER_TENSION_KEYS = ("fastener_id", "tension")
OUT_OF_PLANE_KEYS = ("fz", "mx", "my")
HEEL_AXIS_KEYS = ("axis_id", "x", "y", "direction_angle")
LOAD_COMBINATION_KEYS = (
    "combination_id",
    "title",
    "terms",
    "design_temperature",
)
LOAD_COMBINATION_TERM_KEYS = (
    "case_id",
    "factor",
)
PROJECT_KEYS = (
    "project_id",
    "name",
    "part_designation",
    "drawing_number",
    "revision",
    "notes",
    "unit_system",
)
ANALYSIS_SETTINGS_KEYS = (
    "method_id",
    "method_revision",
)
ASSESSMENT_SETTINGS_KEYS_V4_V6 = (
    "allowable_basis_mode",
    "required_statistical_basis",
)
ASSESSMENT_SETTINGS_KEYS_V7 = (
    "allowable_basis_mode",
    "required_statistical_basis",
    "check_set",
)
ASSESSMENT_SETTINGS_KEYS = (
    "allowable_basis_mode",
    "required_statistical_basis",
    "check_set",
    "shear_out_length_rule",
)
QUANTITY_KEYS = (
    "value",
    "unit",
    "provenance",
    "confidence",
    "source",
    "warnings",
)
ANALYSIS_INPUT_KEYS = ("fasteners", "forces", "free_moments")
FASTENER_DEFINITION_KEYS_V1 = ("fastener_id", "x", "y", "relative_weight")
FASTENER_DEFINITION_KEYS = (
    "fastener_id",
    "x",
    "y",
    "relative_weight",
    "scalar_stiffness",
)
FORCE_DEFINITION_KEYS = ("load_id", "fx", "fy", "x", "y")
FREE_MOMENT_DEFINITION_KEYS = ("load_id", "mz")
LEGACY_IMPORT_KEYS = (
    "format_id",
    "mapping_revision",
    "encoding",
    "title",
    "fasteners",
    "forces",
    "free_moment_n_mm",
)
LEGACY_FASTENER_KEYS = (
    "fastener_id",
    "diameter_mm",
    "x_mm",
    "y_mm",
    "fastener_ultimate_mpa",
    "fastener_modulus_mpa",
    "shear_plane_count",
    "member_1_total_thickness_mm",
    "member_1_ultimate_mpa",
    "member_1_modulus_mpa",
    "member_2_thickness_mm",
    "member_2_ultimate_mpa",
    "member_2_modulus_mpa",
    "raw_flag",
)
LEGACY_FORCE_KEYS = (
    "load_id",
    "magnitude_n",
    "application_x_mm",
    "application_y_mm",
    "angle_deg",
)
RANGE_KEYS = ("minimum", "maximum")
SOURCE_KEYS = (
    "source_id",
    "title",
    "revision",
    "locator",
    "public_url",
    "scope",
    "limitations",
)
APPLICABILITY_KEYS_V3 = (
    "material_family",
    "fastener_kind",
    "material_designation",
    "product_form",
    "condition",
    "direction",
    "thickness_range",
    "temperature_range",
    "statistical_basis",
    "joint_configuration",
    "limitations",
)
APPLICABILITY_KEYS_V4_V5 = (
    "material_family",
    "fastener_kind",
    "material_designation",
    "product_form",
    "condition",
    "direction",
    "thickness_range",
    "diameter_range",
    "temperature_range",
    "statistical_basis",
    "joint_configuration",
    "limitations",
)
APPLICABILITY_KEYS = (
    "material_family",
    "fastener_kind",
    "material_designation",
    "product_form",
    "condition",
    "direction",
    "thickness_range",
    "diameter_range",
    "edge_distance_ratio",
    "temperature_range",
    "statistical_basis",
    "joint_configuration",
    "limitations",
)

# Schema 3 stored the owner's historical basis words. Exact text only:
# no case folding, trimming or fuzzy match. Anything else is data loss
# if it were dropped to None.
_SCHEMA3_STATISTICAL_BASIS = {
    "A-basis": StatisticalBasis.A_BASIS,
    "B-basis": StatisticalBasis.B_BASIS,
    "S-basis": StatisticalBasis.S_BASIS,
}
_SCHEMA3_JOINT_CONFIGURATION = {
    "single_shear": JointConfiguration.SINGLE_SHEAR,
    "symmetric_double_shear": JointConfiguration.SYMMETRIC_DOUBLE_SHEAR,
}
ALLOWABLE_KEYS = (
    "allowable_id",
    "property",
    "basis",
    "value",
    "applicability",
    "source",
)
MEMBER_KEYS = (
    "member_id",
    "material_family",
    "material_designation",
    "product_form",
    "condition",
    "direction",
)
STACK_LAYER_KEYS = ("layer_id", "member_id", "thickness")
SHEAR_PLANE_KEYS = ("shear_plane_id", "first_layer_id", "second_layer_id")
FASTENER_SHEAR_PLANE_KEYS = ("shear_plane_id", "thread_in_shear_plane")
FASTENER_ASSESSMENT_KEYS_V3_V4 = (
    "fastener_id",
    "kind",
    "material_family",
    "material_designation",
    "product_form",
    "condition",
    "direction",
    "diameter",
    "shear_planes",
)
FASTENER_ASSESSMENT_KEYS_V5 = (
    "fastener_id",
    "kind",
    "material_family",
    "material_designation",
    "product_form",
    "condition",
    "direction",
    "diameter",
    "thread_minor_area",
    "shear_planes",
)
FASTENER_ASSESSMENT_KEYS_V6_V9 = (
    "fastener_id",
    "kind",
    "material_family",
    "material_designation",
    "product_form",
    "condition",
    "direction",
    "diameter",
    "thread_minor_area",
    "edge_distances",
    "shear_planes",
)
FASTENER_ASSESSMENT_KEYS_V10_V11 = (
    *FASTENER_ASSESSMENT_KEYS_V6_V9,
    "hole_diameter",
    "thread_tensile_area",
    "preload_max",
    "joint_load_fraction",
)
FASTENER_ASSESSMENT_KEYS = (*FASTENER_ASSESSMENT_KEYS_V10_V11, "preload")
PRELOAD_QUANTITY_KEYS = (
    "nominal_preload",
    "torque",
    "thread_pitch",
    "pitch_diameter",
    "under_head_diameter",
    "prevailing_torque_min",
    "prevailing_torque_max",
    "creep_loss",
    "thermal_gain",
    "thermal_loss",
    "required_clamp",
    "smallest_bearing_area",
)
PRELOAD_NUMBER_KEYS = (
    "torque_tolerance",
    "preload_scatter",
    "thread_friction_min",
    "thread_friction_max",
    "under_head_friction_min",
    "under_head_friction_max",
    "relaxation_fraction",
    "faying_friction",
)
PRELOAD_KEYS = (
    "method",
    "faying_surface",
    "scatter_basis",
    *PRELOAD_QUANTITY_KEYS,
    *PRELOAD_NUMBER_KEYS,
)
PRELOADED_JOINT_FACTOR_KEYS = (
    "ultimate_to_limit_ratio",
    "fitting_factor",
    "separation_factor",
    "slip_factor",
    "yield_factor",
)
PRELOADED_JOINT_FLAG_KEYS = (
    "require_separation",
    "require_slip",
    "require_yield",
    "require_crushing",
    "require_tightening",
)
PRELOADED_JOINT_KEYS = (*PRELOADED_JOINT_FACTOR_KEYS, *PRELOADED_JOINT_FLAG_KEYS)
EDGE_DISTANCE_KEYS_V6_V7 = ("layer_id", "edge_distance")
EDGE_DISTANCE_KEYS = ("layer_id", "edge_distance", "edge_normal_angle")
ASSESSMENT_INPUT_KEYS_THROUGH_V7 = (
    "members",
    "stack_layers",
    "shear_planes",
    "fasteners",
    "design_temperature",
)
ASSESSMENT_INPUT_KEYS_V8_V9 = (
    "members",
    "stack_layers",
    "shear_planes",
    "fasteners",
    "design_temperature",
    "net_sections",
)
ASSESSMENT_INPUT_KEYS_V10_V11 = (*ASSESSMENT_INPUT_KEYS_V8_V9, "heel_axes")
ASSESSMENT_INPUT_KEYS = (*ASSESSMENT_INPUT_KEYS_V10_V11, "preloaded_joint")
NET_SECTION_KEYS = (
    "layer_id",
    "geometry",
    "tension_source",
    "reduction_source",
    "gross_width",
    "holes_in_row",
    "net_area",
    "tension_direction_angle",
    "tension_load",
    "reduction_factor",
)
SNAPSHOT_KEYS = (
    "snapshot_id",
    "library_id",
    "library_revision",
    "content_sha256",
    "allowables",
)

# New projects use the first suffix. Earlier builds wrote the second one with the
# same content, so such a file can still be opened and saved.
PROJECT_SUFFIX = ".joint"
PROJECT_SUFFIXES = (PROJECT_SUFFIX, ".nytx")
_NYT_SUFFIX = ".nyt"


def _require_mapping(value: object, label: str) -> dict[str, object]:
    if not isinstance(value, dict):
        raise InvalidEnvelopeError("INVALID_TYPE", f"{label} must be a JSON object.")
    for key in value:
        if not isinstance(key, str):
            raise InvalidEnvelopeError("INVALID_TYPE", f"{label} keys must be strings.")
    return value


def _require_exact_keys(data: Mapping[str, object], expected: tuple[str, ...], label: str) -> None:
    missing = [key for key in expected if key not in data]
    extra = sorted(set(data) - set(expected))
    if missing:
        raise InvalidEnvelopeError(
            "MISSING_FIELD",
            f"{label} missing required field(s): {', '.join(missing)}.",
        )
    if extra:
        raise InvalidEnvelopeError(
            "UNKNOWN_FIELD",
            f"{label} contains unknown field(s): {', '.join(extra)}.",
        )


def _require_str(value: object, label: str) -> str:
    if not isinstance(value, str):
        raise InvalidEnvelopeError("INVALID_TYPE", f"{label} must be a string.")
    return value


def _require_str_or_none(value: object, label: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise InvalidEnvelopeError("INVALID_TYPE", f"{label} must be a string or null.")
    return value


def _require_int(value: object, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise InvalidEnvelopeError("INVALID_TYPE", f"{label} must be an integer.")
    return value


def _require_non_negative_int(value: object, label: str) -> int:
    number = _require_int(value, label)
    if number < 0:
        raise InvalidEnvelopeError(
            "INVALID_INPUT_REVISION",
            f"{label} must be greater than or equal to zero.",
        )
    return number


def _require_list(value: object, label: str) -> list[object]:
    if not isinstance(value, list):
        raise InvalidEnvelopeError("INVALID_TYPE", f"{label} must be a JSON array.")
    return value


def _require_json_number(value: object, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise InvalidEnvelopeError("INVALID_TYPE", f"{label} must be a JSON number.")
    return float(value)


def _require_finite_json_number(value: object, label: str) -> float:
    number = _require_json_number(value, label)
    if not math.isfinite(number):
        raise InvalidEnvelopeError("NON_FINITE_VALUE", f"{label} must be a finite number.")
    return number


def _require_bool(value: object, label: str) -> bool:
    if not isinstance(value, bool):
        raise InvalidEnvelopeError("INVALID_TYPE", f"{label} must be a JSON boolean.")
    return value


def _require_string_tuple(value: object, label: str) -> tuple[str, ...]:
    items = _require_list(value, label)
    strings: list[str] = []
    for item in items:
        if not isinstance(item, str):
            raise InvalidEnvelopeError(
                "INVALID_TYPE",
                f"{label} must be an array of strings.",
            )
        strings.append(item)
    return tuple(strings)


def _enum_from_text[E: StrEnum](value: object, enum_type: type[E], label: str) -> E:
    text = _require_str(value, label)
    try:
        return enum_type(text)
    except ValueError as exc:
        raise InvalidEnvelopeError(
            "UNKNOWN_ENUM_VALUE",
            f"{label} {text!r} is not a known {enum_type.__name__} value.",
        ) from exc


def _optional_enum_from_text[E: StrEnum](
    value: object,
    enum_type: type[E],
    label: str,
) -> E | None:
    if value is None:
        return None
    return _enum_from_text(value, enum_type, label)


def _compact_json(mapping: Mapping[str, object]) -> str:
    return json.dumps(
        mapping,
        ensure_ascii=False,
        allow_nan=False,
        separators=(",", ":"),
    )


def _require_content_sha256(value: object, label: str) -> str:
    digest = _require_str(value, label)
    if len(digest) != 64 or any(character not in _LOWER_HEX for character in digest):
        raise InvalidEnvelopeError(
            "INVALID_CONTENT_SHA256",
            f"{label} must be 64 lowercase hexadecimal characters.",
        )
    return digest


def _snapshot_content_sha256(payload: Mapping[str, object]) -> str:
    return hashlib.sha256(_compact_json(payload).encode("utf-8")).hexdigest()


def quantity_to_mapping(quantity: Quantity) -> dict[str, object]:
    """Map a domain quantity to a JSON object with stable key order."""

    return {
        "value": quantity.value,
        "unit": quantity.unit,
        "provenance": quantity.provenance.value,
        "confidence": quantity.confidence,
        "source": quantity.source,
        "warnings": list(quantity.warnings),
    }


def quantity_from_mapping(value: object, label: str = "quantity") -> Quantity:
    """Build a domain quantity from a JSON object. No field is defaulted."""

    data = _require_mapping(value, label)
    _require_exact_keys(data, QUANTITY_KEYS, label)
    warnings_value = data["warnings"]
    if not isinstance(warnings_value, list) or not all(
        isinstance(item, str) for item in warnings_value
    ):
        raise InvalidEnvelopeError(
            "INVALID_TYPE",
            f"{label}.warnings must be an array of strings.",
        )
    provenance_text = _require_str(data["provenance"], f"{label}.provenance")
    try:
        provenance = Provenance(provenance_text)
    except ValueError as exc:
        raise InvalidEnvelopeError(
            "UNKNOWN_ENUM_VALUE",
            f"{label}.provenance {provenance_text!r} is not a known provenance.",
        ) from exc
    try:
        return Quantity(
            value=_require_json_number(data["value"], f"{label}.value"),
            unit=_require_str(data["unit"], f"{label}.unit"),
            provenance=provenance,
            confidence=_require_json_number(data["confidence"], f"{label}.confidence"),
            source=_require_str_or_none(data["source"], f"{label}.source"),
            warnings=tuple(warnings_value),
        )
    except DomainError as exc:
        raise InvalidEnvelopeError(exc.code, str(exc)) from exc


def _project_to_mapping(project: Project) -> dict[str, object]:
    return {
        "project_id": project.project_id,
        "name": project.name,
        "part_designation": project.part_designation,
        "drawing_number": project.drawing_number,
        "revision": project.revision,
        "notes": project.notes,
        "unit_system": project.unit_system.value,
    }


def _project_from_mapping(value: object) -> Project:
    data = _require_mapping(value, "project")
    _require_exact_keys(data, PROJECT_KEYS, "project")
    unit_text = _require_str(data["unit_system"], "project.unit_system")
    try:
        unit_system = UnitSystem(unit_text)
    except ValueError as exc:
        raise InvalidEnvelopeError(
            "UNKNOWN_ENUM_VALUE",
            f"project.unit_system {unit_text!r} is not a known unit system.",
        ) from exc
    try:
        return Project(
            project_id=_require_str(data["project_id"], "project.project_id"),
            name=_require_str(data["name"], "project.name"),
            part_designation=_require_str_or_none(
                data["part_designation"],
                "project.part_designation",
            ),
            drawing_number=_require_str_or_none(
                data["drawing_number"],
                "project.drawing_number",
            ),
            revision=_require_str_or_none(data["revision"], "project.revision"),
            notes=_require_str_or_none(data["notes"], "project.notes"),
            unit_system=unit_system,
        )
    except DomainError as exc:
        raise InvalidEnvelopeError(exc.code, str(exc)) from exc


def _analysis_settings_to_mapping(settings: AnalysisSettings) -> dict[str, object]:
    return {
        "method_id": settings.method_id,
        "method_revision": settings.method_revision,
    }


def _analysis_settings_from_mapping(value: object) -> AnalysisSettings:
    data = _require_mapping(value, "analysis_settings")
    _require_exact_keys(data, ANALYSIS_SETTINGS_KEYS, "analysis_settings")
    try:
        return AnalysisSettings(
            method_id=_require_str(data["method_id"], "analysis_settings.method_id"),
            method_revision=_require_str(
                data["method_revision"],
                "analysis_settings.method_revision",
            ),
        )
    except DomainError as exc:
        raise InvalidEnvelopeError(exc.code, str(exc)) from exc


def _assessment_settings_to_mapping(settings: AssessmentSettings) -> dict[str, object]:
    basis = settings.required_statistical_basis
    return {
        "allowable_basis_mode": settings.allowable_basis_mode.value,
        "required_statistical_basis": None if basis is None else basis.value,
        "check_set": settings.check_set.value,
        "shear_out_length_rule": settings.shear_out_length_rule.value,
    }


def _assessment_settings_from_mapping(
    value: object,
    *,
    schema_version: int,
) -> AssessmentSettings:
    data = _require_mapping(value, "assessment_settings")
    if schema_version <= SCHEMA_VERSION_V6:
        # Schemas 4-6 store the two basis keys only. check_set migrates to
        # the public set. A present check_set key is UNKNOWN_FIELD.
        _require_exact_keys(data, ASSESSMENT_SETTINGS_KEYS_V4_V6, "assessment_settings")
        check_set = AssessmentCheckSet.PUBLIC_NASA_MIL
        shear_out_length_rule = ShearOutLengthRule.EDGE_MINUS_RADIUS
    elif schema_version == SCHEMA_VERSION_V7:
        # Schema 7 has check_set and no shear_out_length_rule. Absence
        # migrates to EDGE_MINUS_RADIUS. A present key is UNKNOWN_FIELD.
        _require_exact_keys(data, ASSESSMENT_SETTINGS_KEYS_V7, "assessment_settings")
        check_set = _enum_from_text(
            data["check_set"],
            AssessmentCheckSet,
            "assessment_settings.check_set",
        )
        shear_out_length_rule = ShearOutLengthRule.EDGE_MINUS_RADIUS
    else:
        _require_exact_keys(data, ASSESSMENT_SETTINGS_KEYS, "assessment_settings")
        check_set = _enum_from_text(
            data["check_set"],
            AssessmentCheckSet,
            "assessment_settings.check_set",
        )
        shear_out_length_rule = _enum_from_text(
            data["shear_out_length_rule"],
            ShearOutLengthRule,
            "assessment_settings.shear_out_length_rule",
        )
    try:
        return AssessmentSettings(
            allowable_basis_mode=_enum_from_text(
                data["allowable_basis_mode"],
                AllowableBasisMode,
                "assessment_settings.allowable_basis_mode",
            ),
            required_statistical_basis=_optional_enum_from_text(
                data["required_statistical_basis"],
                StatisticalBasis,
                "assessment_settings.required_statistical_basis",
            ),
            check_set=check_set,
            shear_out_length_rule=shear_out_length_rule,
        )
    except DomainError as exc:
        raise InvalidEnvelopeError(exc.code, str(exc)) from exc


def _analysis_input_to_mapping(definition: RigidPlanarDefinition) -> dict[str, object]:
    return {
        "fasteners": [
            {
                "fastener_id": item.fastener_id,
                "x": quantity_to_mapping(item.x),
                "y": quantity_to_mapping(item.y),
                "relative_weight": quantity_to_mapping(item.relative_weight),
                "scalar_stiffness": (
                    None
                    if item.scalar_stiffness is None
                    else quantity_to_mapping(item.scalar_stiffness)
                ),
            }
            for item in definition.fasteners
        ],
        "forces": [
            {
                "load_id": item.load_id,
                "fx": quantity_to_mapping(item.fx),
                "fy": quantity_to_mapping(item.fy),
                "x": quantity_to_mapping(item.x),
                "y": quantity_to_mapping(item.y),
            }
            for item in definition.forces
        ],
        "free_moments": [
            {"load_id": item.load_id, "mz": quantity_to_mapping(item.mz)}
            for item in definition.free_moments
        ],
    }


def _optional_quantity_from_mapping(value: object, label: str) -> Quantity | None:
    if value is None:
        return None
    return quantity_from_mapping(value, label)


def _analysis_input_from_mapping(value: object, *, schema_version: int) -> RigidPlanarDefinition:
    data = _require_mapping(value, "analysis_input")
    _require_exact_keys(data, ANALYSIS_INPUT_KEYS, "analysis_input")
    fastener_values = _require_list(data["fasteners"], "analysis_input.fasteners")
    force_values = _require_list(data["forces"], "analysis_input.forces")
    moment_values = _require_list(data["free_moments"], "analysis_input.free_moments")
    fastener_keys: tuple[str, ...]
    if schema_version == SCHEMA_VERSION_V1:
        fastener_keys = FASTENER_DEFINITION_KEYS_V1
    else:
        fastener_keys = FASTENER_DEFINITION_KEYS

    fasteners: list[RigidPlanarFastenerDefinition] = []
    for index, value_item in enumerate(fastener_values):
        label = f"analysis_input.fasteners[{index}]"
        item = _require_mapping(value_item, label)
        _require_exact_keys(item, fastener_keys, label)
        try:
            if schema_version == SCHEMA_VERSION_V1:
                scalar_stiffness = None
            else:
                scalar_stiffness = _optional_quantity_from_mapping(
                    item["scalar_stiffness"],
                    f"{label}.scalar_stiffness",
                )
            definition = RigidPlanarFastenerDefinition(
                fastener_id=_require_str(item["fastener_id"], f"{label}.fastener_id"),
                x=quantity_from_mapping(item["x"], f"{label}.x"),
                y=quantity_from_mapping(item["y"], f"{label}.y"),
                relative_weight=quantity_from_mapping(
                    item["relative_weight"],
                    f"{label}.relative_weight",
                ),
                scalar_stiffness=scalar_stiffness,
            )
        except DomainError as exc:
            raise InvalidEnvelopeError(exc.code, str(exc)) from exc
        fasteners.append(definition)

    forces: list[PlanarForceDefinition] = []
    for index, value_item in enumerate(force_values):
        label = f"analysis_input.forces[{index}]"
        item = _require_mapping(value_item, label)
        _require_exact_keys(item, FORCE_DEFINITION_KEYS, label)
        try:
            definition_force = PlanarForceDefinition(
                load_id=_require_str(item["load_id"], f"{label}.load_id"),
                fx=quantity_from_mapping(item["fx"], f"{label}.fx"),
                fy=quantity_from_mapping(item["fy"], f"{label}.fy"),
                x=quantity_from_mapping(item["x"], f"{label}.x"),
                y=quantity_from_mapping(item["y"], f"{label}.y"),
            )
        except DomainError as exc:
            raise InvalidEnvelopeError(exc.code, str(exc)) from exc
        forces.append(definition_force)

    moments: list[FreeMomentDefinition] = []
    for index, value_item in enumerate(moment_values):
        label = f"analysis_input.free_moments[{index}]"
        item = _require_mapping(value_item, label)
        _require_exact_keys(item, FREE_MOMENT_DEFINITION_KEYS, label)
        try:
            definition_moment = FreeMomentDefinition(
                load_id=_require_str(item["load_id"], f"{label}.load_id"),
                mz=quantity_from_mapping(item["mz"], f"{label}.mz"),
            )
        except DomainError as exc:
            raise InvalidEnvelopeError(exc.code, str(exc)) from exc
        moments.append(definition_moment)
    try:
        return RigidPlanarDefinition(
            fasteners=tuple(fasteners),
            forces=tuple(forces),
            free_moments=tuple(moments),
        )
    except DomainError as exc:
        raise InvalidEnvelopeError(exc.code, str(exc)) from exc


def _legacy_fastener_to_mapping(item: LegacyNytFastenerRecord) -> dict[str, object]:
    return {
        "fastener_id": item.fastener_id,
        "diameter_mm": item.diameter_mm,
        "x_mm": item.x_mm,
        "y_mm": item.y_mm,
        "fastener_ultimate_mpa": item.fastener_ultimate_mpa,
        "fastener_modulus_mpa": item.fastener_modulus_mpa,
        "shear_plane_count": item.shear_plane_count,
        "member_1_total_thickness_mm": item.member_1_total_thickness_mm,
        "member_1_ultimate_mpa": item.member_1_ultimate_mpa,
        "member_1_modulus_mpa": item.member_1_modulus_mpa,
        "member_2_thickness_mm": item.member_2_thickness_mm,
        "member_2_ultimate_mpa": item.member_2_ultimate_mpa,
        "member_2_modulus_mpa": item.member_2_modulus_mpa,
        "raw_flag": item.raw_flag,
    }


def _legacy_force_to_mapping(item: LegacyNytForceRecord) -> dict[str, object]:
    return {
        "load_id": item.load_id,
        "magnitude_n": item.magnitude_n,
        "application_x_mm": item.application_x_mm,
        "application_y_mm": item.application_y_mm,
        "angle_deg": item.angle_deg,
    }


def _legacy_import_to_mapping(snapshot: LegacyNytSnapshot | None) -> dict[str, object] | None:
    if snapshot is None:
        return None
    return {
        "format_id": snapshot.format_id,
        "mapping_revision": snapshot.mapping_revision,
        "encoding": snapshot.encoding,
        "title": snapshot.title,
        "fasteners": [_legacy_fastener_to_mapping(item) for item in snapshot.fasteners],
        "forces": [_legacy_force_to_mapping(item) for item in snapshot.forces],
        "free_moment_n_mm": snapshot.free_moment_n_mm,
    }


def _legacy_fastener_from_mapping(value: object, label: str) -> LegacyNytFastenerRecord:
    item = _require_mapping(value, label)
    _require_exact_keys(item, LEGACY_FASTENER_KEYS, label)
    raw_flag = item["raw_flag"]
    if not isinstance(raw_flag, str):
        raise InvalidEnvelopeError("INVALID_TYPE", f"{label}.raw_flag must be a string.")
    try:
        return LegacyNytFastenerRecord(
            fastener_id=_require_str(item["fastener_id"], f"{label}.fastener_id"),
            diameter_mm=_require_finite_json_number(item["diameter_mm"], f"{label}.diameter_mm"),
            x_mm=_require_finite_json_number(item["x_mm"], f"{label}.x_mm"),
            y_mm=_require_finite_json_number(item["y_mm"], f"{label}.y_mm"),
            fastener_ultimate_mpa=_require_finite_json_number(
                item["fastener_ultimate_mpa"],
                f"{label}.fastener_ultimate_mpa",
            ),
            fastener_modulus_mpa=_require_finite_json_number(
                item["fastener_modulus_mpa"],
                f"{label}.fastener_modulus_mpa",
            ),
            shear_plane_count=_require_finite_json_number(
                item["shear_plane_count"],
                f"{label}.shear_plane_count",
            ),
            member_1_total_thickness_mm=_require_finite_json_number(
                item["member_1_total_thickness_mm"],
                f"{label}.member_1_total_thickness_mm",
            ),
            member_1_ultimate_mpa=_require_finite_json_number(
                item["member_1_ultimate_mpa"],
                f"{label}.member_1_ultimate_mpa",
            ),
            member_1_modulus_mpa=_require_finite_json_number(
                item["member_1_modulus_mpa"],
                f"{label}.member_1_modulus_mpa",
            ),
            member_2_thickness_mm=_require_finite_json_number(
                item["member_2_thickness_mm"],
                f"{label}.member_2_thickness_mm",
            ),
            member_2_ultimate_mpa=_require_finite_json_number(
                item["member_2_ultimate_mpa"],
                f"{label}.member_2_ultimate_mpa",
            ),
            member_2_modulus_mpa=_require_finite_json_number(
                item["member_2_modulus_mpa"],
                f"{label}.member_2_modulus_mpa",
            ),
            raw_flag=raw_flag,
        )
    except DomainError as exc:
        raise InvalidEnvelopeError(exc.code, str(exc)) from exc


def _legacy_force_from_mapping(value: object, label: str) -> LegacyNytForceRecord:
    item = _require_mapping(value, label)
    _require_exact_keys(item, LEGACY_FORCE_KEYS, label)
    try:
        return LegacyNytForceRecord(
            load_id=_require_str(item["load_id"], f"{label}.load_id"),
            magnitude_n=_require_finite_json_number(item["magnitude_n"], f"{label}.magnitude_n"),
            application_x_mm=_require_finite_json_number(
                item["application_x_mm"],
                f"{label}.application_x_mm",
            ),
            application_y_mm=_require_finite_json_number(
                item["application_y_mm"],
                f"{label}.application_y_mm",
            ),
            angle_deg=_require_finite_json_number(item["angle_deg"], f"{label}.angle_deg"),
        )
    except DomainError as exc:
        raise InvalidEnvelopeError(exc.code, str(exc)) from exc


def _legacy_import_from_mapping(value: object) -> LegacyNytSnapshot | None:
    if value is None:
        return None
    data = _require_mapping(value, "legacy_import")
    _require_exact_keys(data, LEGACY_IMPORT_KEYS, "legacy_import")
    format_id = _require_str(data["format_id"], "legacy_import.format_id")
    if format_id != LEGACY_NYT_FORMAT_ID:
        raise InvalidEnvelopeError(
            "INVALID_LEGACY_FORMAT",
            f"legacy_import.format_id {format_id!r} is not supported.",
        )
    mapping_revision = _require_int(data["mapping_revision"], "legacy_import.mapping_revision")
    if mapping_revision != LEGACY_NYT_MAPPING_REVISION:
        raise InvalidEnvelopeError(
            "UNSUPPORTED_LEGACY_MAPPING",
            (
                f"legacy_import.mapping_revision {mapping_revision} is not supported; "
                f"expected {LEGACY_NYT_MAPPING_REVISION}."
            ),
        )
    fastener_values = _require_list(data["fasteners"], "legacy_import.fasteners")
    force_values = _require_list(data["forces"], "legacy_import.forces")
    fasteners = tuple(
        _legacy_fastener_from_mapping(item, f"legacy_import.fasteners[{index}]")
        for index, item in enumerate(fastener_values)
    )
    forces = tuple(
        _legacy_force_from_mapping(item, f"legacy_import.forces[{index}]")
        for index, item in enumerate(force_values)
    )
    try:
        return LegacyNytSnapshot(
            format_id=format_id,
            mapping_revision=mapping_revision,
            encoding=_require_str(data["encoding"], "legacy_import.encoding"),
            title=_require_str(data["title"], "legacy_import.title"),
            fasteners=fasteners,
            forces=forces,
            free_moment_n_mm=_require_finite_json_number(
                data["free_moment_n_mm"],
                "legacy_import.free_moment_n_mm",
            ),
        )
    except DomainError as exc:
        raise InvalidEnvelopeError(exc.code, str(exc)) from exc


def _quantity_range_to_mapping(span: QuantityRange) -> dict[str, object]:
    return {
        "minimum": quantity_to_mapping(span.minimum),
        "maximum": quantity_to_mapping(span.maximum),
    }


def _quantity_range_from_mapping(value: object, label: str) -> QuantityRange:
    data = _require_mapping(value, label)
    _require_exact_keys(data, RANGE_KEYS, label)
    try:
        return QuantityRange(
            minimum=quantity_from_mapping(data["minimum"], f"{label}.minimum"),
            maximum=quantity_from_mapping(data["maximum"], f"{label}.maximum"),
        )
    except DomainError as exc:
        raise InvalidEnvelopeError(exc.code, str(exc)) from exc


def _optional_quantity_range_from_mapping(value: object, label: str) -> QuantityRange | None:
    if value is None:
        return None
    return _quantity_range_from_mapping(value, label)


def _source_to_mapping(source: AssessmentSource) -> dict[str, object]:
    return {
        "source_id": source.source_id,
        "title": source.title,
        "revision": source.revision,
        "locator": source.locator,
        "public_url": source.public_url,
        "scope": source.scope,
        "limitations": list(source.limitations),
    }


def _source_from_mapping(value: object, label: str) -> AssessmentSource:
    data = _require_mapping(value, label)
    _require_exact_keys(data, SOURCE_KEYS, label)
    try:
        return AssessmentSource(
            source_id=_require_str(data["source_id"], f"{label}.source_id"),
            title=_require_str(data["title"], f"{label}.title"),
            revision=_require_str(data["revision"], f"{label}.revision"),
            locator=_require_str(data["locator"], f"{label}.locator"),
            public_url=_require_str_or_none(data["public_url"], f"{label}.public_url"),
            scope=_require_str(data["scope"], f"{label}.scope"),
            limitations=_require_string_tuple(data["limitations"], f"{label}.limitations"),
        )
    except DomainError as exc:
        raise InvalidEnvelopeError(exc.code, str(exc)) from exc


def _applicability_to_mapping(applicability: AllowableApplicability) -> dict[str, object]:
    return {
        "material_family": (
            None if applicability.material_family is None else applicability.material_family.value
        ),
        "fastener_kind": (
            None if applicability.fastener_kind is None else applicability.fastener_kind.value
        ),
        "material_designation": applicability.material_designation,
        "product_form": applicability.product_form,
        "condition": applicability.condition,
        "direction": applicability.direction,
        "thickness_range": (
            None
            if applicability.thickness_range is None
            else _quantity_range_to_mapping(applicability.thickness_range)
        ),
        "diameter_range": (
            None
            if applicability.diameter_range is None
            else _quantity_range_to_mapping(applicability.diameter_range)
        ),
        "edge_distance_ratio": (
            None
            if applicability.edge_distance_ratio is None
            else quantity_to_mapping(applicability.edge_distance_ratio)
        ),
        "temperature_range": (
            None
            if applicability.temperature_range is None
            else _quantity_range_to_mapping(applicability.temperature_range)
        ),
        "statistical_basis": (
            None
            if applicability.statistical_basis is None
            else applicability.statistical_basis.value
        ),
        "joint_configuration": (
            None
            if applicability.joint_configuration is None
            else applicability.joint_configuration.value
        ),
        "limitations": list(applicability.limitations),
    }


def _applicability_to_schema45_mapping(
    applicability: AllowableApplicability,
) -> dict[str, object]:
    """Schema-4/5 applicability. ``edge_distance_ratio`` is not in the digest."""

    full = _applicability_to_mapping(applicability)
    return {key: full[key] for key in APPLICABILITY_KEYS_V4_V5}


def _applicability_from_mapping(
    value: object,
    label: str,
    *,
    applicability_keys: tuple[str, ...] = APPLICABILITY_KEYS,
) -> AllowableApplicability:
    data = _require_mapping(value, label)
    _require_exact_keys(data, applicability_keys, label)
    if "edge_distance_ratio" in applicability_keys:
        edge_distance_ratio = _optional_quantity_from_mapping(
            data["edge_distance_ratio"],
            f"{label}.edge_distance_ratio",
        )
    else:
        edge_distance_ratio = None
    try:
        return AllowableApplicability(
            material_family=_optional_enum_from_text(
                data["material_family"],
                MaterialFamily,
                f"{label}.material_family",
            ),
            fastener_kind=_optional_enum_from_text(
                data["fastener_kind"],
                FastenerKind,
                f"{label}.fastener_kind",
            ),
            material_designation=_require_str_or_none(
                data["material_designation"],
                f"{label}.material_designation",
            ),
            product_form=_require_str_or_none(data["product_form"], f"{label}.product_form"),
            condition=_require_str_or_none(data["condition"], f"{label}.condition"),
            direction=_require_str_or_none(data["direction"], f"{label}.direction"),
            thickness_range=_optional_quantity_range_from_mapping(
                data["thickness_range"],
                f"{label}.thickness_range",
            ),
            diameter_range=_optional_quantity_range_from_mapping(
                data["diameter_range"],
                f"{label}.diameter_range",
            ),
            edge_distance_ratio=edge_distance_ratio,
            temperature_range=_optional_quantity_range_from_mapping(
                data["temperature_range"],
                f"{label}.temperature_range",
            ),
            statistical_basis=_optional_enum_from_text(
                data["statistical_basis"],
                StatisticalBasis,
                f"{label}.statistical_basis",
            ),
            joint_configuration=_optional_enum_from_text(
                data["joint_configuration"],
                JointConfiguration,
                f"{label}.joint_configuration",
            ),
            limitations=_require_string_tuple(data["limitations"], f"{label}.limitations"),
        )
    except DomainError as exc:
        raise InvalidEnvelopeError(exc.code, str(exc)) from exc


def _allowable_to_mapping(allowable: AllowableDefinition) -> dict[str, object]:
    return {
        "allowable_id": allowable.allowable_id,
        "property": allowable.property.value,
        "basis": allowable.basis.value,
        "value": quantity_to_mapping(allowable.value),
        "applicability": _applicability_to_mapping(allowable.applicability),
        "source": _source_to_mapping(allowable.source),
    }


def _allowable_to_schema45_mapping(allowable: AllowableDefinition) -> dict[str, object]:
    """Schema-4/5 claim mapping used to verify a hash before schema-6 migration."""

    full = _allowable_to_mapping(allowable)
    return {
        "allowable_id": full["allowable_id"],
        "property": full["property"],
        "basis": full["basis"],
        "value": full["value"],
        "applicability": _applicability_to_schema45_mapping(allowable.applicability),
        "source": full["source"],
    }


def _allowable_from_mapping(
    value: object,
    label: str,
    *,
    applicability_keys: tuple[str, ...] = APPLICABILITY_KEYS,
) -> AllowableDefinition:
    data = _require_mapping(value, label)
    _require_exact_keys(data, ALLOWABLE_KEYS, label)
    try:
        return AllowableDefinition(
            allowable_id=_require_str(data["allowable_id"], f"{label}.allowable_id"),
            property=_enum_from_text(data["property"], AllowableProperty, f"{label}.property"),
            basis=_enum_from_text(data["basis"], AllowableBasis, f"{label}.basis"),
            value=quantity_from_mapping(data["value"], f"{label}.value"),
            applicability=_applicability_from_mapping(
                data["applicability"],
                f"{label}.applicability",
                applicability_keys=applicability_keys,
            ),
            source=_source_from_mapping(data["source"], f"{label}.source"),
        )
    except DomainError as exc:
        raise InvalidEnvelopeError(exc.code, str(exc)) from exc


def _member_to_mapping(member: MemberDefinition) -> dict[str, object]:
    return {
        "member_id": member.member_id,
        "material_family": member.material_family.value,
        "material_designation": member.material_designation,
        "product_form": member.product_form,
        "condition": member.condition,
        "direction": member.direction,
    }


def _member_from_mapping(value: object, label: str) -> MemberDefinition:
    data = _require_mapping(value, label)
    _require_exact_keys(data, MEMBER_KEYS, label)
    try:
        return MemberDefinition(
            member_id=_require_str(data["member_id"], f"{label}.member_id"),
            material_family=_enum_from_text(
                data["material_family"],
                MaterialFamily,
                f"{label}.material_family",
            ),
            material_designation=_require_str(
                data["material_designation"],
                f"{label}.material_designation",
            ),
            product_form=_require_str(data["product_form"], f"{label}.product_form"),
            condition=_require_str(data["condition"], f"{label}.condition"),
            direction=_require_str(data["direction"], f"{label}.direction"),
        )
    except DomainError as exc:
        raise InvalidEnvelopeError(exc.code, str(exc)) from exc


def _stack_layer_to_mapping(layer: StackLayerDefinition) -> dict[str, object]:
    return {
        "layer_id": layer.layer_id,
        "member_id": layer.member_id,
        "thickness": quantity_to_mapping(layer.thickness),
    }


def _stack_layer_from_mapping(value: object, label: str) -> StackLayerDefinition:
    data = _require_mapping(value, label)
    _require_exact_keys(data, STACK_LAYER_KEYS, label)
    try:
        return StackLayerDefinition(
            layer_id=_require_str(data["layer_id"], f"{label}.layer_id"),
            member_id=_require_str(data["member_id"], f"{label}.member_id"),
            thickness=quantity_from_mapping(data["thickness"], f"{label}.thickness"),
        )
    except DomainError as exc:
        raise InvalidEnvelopeError(exc.code, str(exc)) from exc


def _shear_plane_to_mapping(plane: ShearPlaneDefinition) -> dict[str, object]:
    return {
        "shear_plane_id": plane.shear_plane_id,
        "first_layer_id": plane.first_layer_id,
        "second_layer_id": plane.second_layer_id,
    }


def _shear_plane_from_mapping(value: object, label: str) -> ShearPlaneDefinition:
    data = _require_mapping(value, label)
    _require_exact_keys(data, SHEAR_PLANE_KEYS, label)
    try:
        return ShearPlaneDefinition(
            shear_plane_id=_require_str(data["shear_plane_id"], f"{label}.shear_plane_id"),
            first_layer_id=_require_str(data["first_layer_id"], f"{label}.first_layer_id"),
            second_layer_id=_require_str(data["second_layer_id"], f"{label}.second_layer_id"),
        )
    except DomainError as exc:
        raise InvalidEnvelopeError(exc.code, str(exc)) from exc


def _fastener_shear_plane_to_mapping(plane: FastenerShearPlane) -> dict[str, object]:
    return {
        "shear_plane_id": plane.shear_plane_id,
        "thread_in_shear_plane": plane.thread_in_shear_plane,
    }


def _fastener_shear_plane_from_mapping(value: object, label: str) -> FastenerShearPlane:
    data = _require_mapping(value, label)
    _require_exact_keys(data, FASTENER_SHEAR_PLANE_KEYS, label)
    try:
        return FastenerShearPlane(
            shear_plane_id=_require_str(data["shear_plane_id"], f"{label}.shear_plane_id"),
            thread_in_shear_plane=_require_bool(
                data["thread_in_shear_plane"],
                f"{label}.thread_in_shear_plane",
            ),
        )
    except DomainError as exc:
        raise InvalidEnvelopeError(exc.code, str(exc)) from exc


def _fastener_assessment_to_mapping(
    fastener: FastenerAssessmentDefinition,
) -> dict[str, object]:
    return {
        "fastener_id": fastener.fastener_id,
        "kind": fastener.kind.value,
        "material_family": fastener.material_family.value,
        "material_designation": fastener.material_designation,
        "product_form": fastener.product_form,
        "condition": fastener.condition,
        "direction": fastener.direction,
        "diameter": quantity_to_mapping(fastener.diameter),
        "thread_minor_area": (
            None
            if fastener.thread_minor_area is None
            else quantity_to_mapping(fastener.thread_minor_area)
        ),
        "edge_distances": [
            _edge_distance_to_mapping(item) for item in fastener.edge_distances
        ],
        "shear_planes": [
            _fastener_shear_plane_to_mapping(item) for item in fastener.shear_planes
        ],
        "hole_diameter": _optional_quantity_to_mapping(fastener.hole_diameter),
        "thread_tensile_area": _optional_quantity_to_mapping(fastener.thread_tensile_area),
        "preload_max": _optional_quantity_to_mapping(fastener.preload_max),
        "joint_load_fraction": fastener.joint_load_fraction,
        "preload": _preload_to_mapping(fastener.preload),
    }


def _preload_to_mapping(preload: BoltPreloadDefinition | None) -> dict[str, object] | None:
    if preload is None:
        return None
    mapping: dict[str, object] = {
        "method": preload.method.value,
        "faying_surface": preload.faying_surface.value,
        "scatter_basis": None if preload.scatter_basis is None else preload.scatter_basis.value,
    }
    for key in PRELOAD_QUANTITY_KEYS:
        mapping[key] = _optional_quantity_to_mapping(getattr(preload, key))
    for key in PRELOAD_NUMBER_KEYS:
        mapping[key] = getattr(preload, key)
    return mapping


def _optional_number(value: object, label: str) -> float | None:
    return None if value is None else _require_finite_json_number(value, label)


def _preload_from_mapping(value: object, label: str) -> BoltPreloadDefinition | None:
    if value is None:
        return None
    data = _require_mapping(value, label)
    _require_exact_keys(data, PRELOAD_KEYS, label)
    quantities = {
        key: _optional_quantity_from_mapping(data[key], f"{label}.{key}")
        for key in PRELOAD_QUANTITY_KEYS
    }
    numbers = {
        key: _optional_number(data[key], f"{label}.{key}") for key in PRELOAD_NUMBER_KEYS
    }
    try:
        return BoltPreloadDefinition(
            method=_enum_from_text(data["method"], PreloadMethod, f"{label}.method"),
            faying_surface=_enum_from_text(
                data["faying_surface"], FayingSurface, f"{label}.faying_surface"
            ),
            scatter_basis=(
                None
                if data["scatter_basis"] is None
                else _enum_from_text(
                    data["scatter_basis"], ScatterBasis, f"{label}.scatter_basis"
                )
            ),
            nominal_preload=quantities["nominal_preload"],
            torque=quantities["torque"],
            thread_pitch=quantities["thread_pitch"],
            pitch_diameter=quantities["pitch_diameter"],
            under_head_diameter=quantities["under_head_diameter"],
            prevailing_torque_min=quantities["prevailing_torque_min"],
            prevailing_torque_max=quantities["prevailing_torque_max"],
            creep_loss=quantities["creep_loss"],
            thermal_gain=quantities["thermal_gain"],
            thermal_loss=quantities["thermal_loss"],
            required_clamp=quantities["required_clamp"],
            smallest_bearing_area=quantities["smallest_bearing_area"],
            torque_tolerance=numbers["torque_tolerance"],
            preload_scatter=numbers["preload_scatter"],
            thread_friction_min=numbers["thread_friction_min"],
            thread_friction_max=numbers["thread_friction_max"],
            under_head_friction_min=numbers["under_head_friction_min"],
            under_head_friction_max=numbers["under_head_friction_max"],
            relaxation_fraction=numbers["relaxation_fraction"],
            faying_friction=numbers["faying_friction"],
        )
    except DomainError as exc:
        raise InvalidEnvelopeError(exc.code, str(exc)) from exc


def _preloaded_joint_to_mapping(joint: PreloadedJointSettings) -> dict[str, object]:
    return {key: getattr(joint, key) for key in PRELOADED_JOINT_KEYS}


def _preloaded_joint_from_mapping(value: object, label: str) -> PreloadedJointSettings:
    data = _require_mapping(value, label)
    _require_exact_keys(data, PRELOADED_JOINT_KEYS, label)
    factors = {
        key: _optional_number(data[key], f"{label}.{key}")
        for key in PRELOADED_JOINT_FACTOR_KEYS
    }
    flags = {key: _require_bool(data[key], f"{label}.{key}") for key in PRELOADED_JOINT_FLAG_KEYS}
    try:
        return PreloadedJointSettings(
            ultimate_to_limit_ratio=factors["ultimate_to_limit_ratio"],
            fitting_factor=factors["fitting_factor"],
            separation_factor=factors["separation_factor"],
            slip_factor=factors["slip_factor"],
            yield_factor=factors["yield_factor"],
            require_separation=flags["require_separation"],
            require_slip=flags["require_slip"],
            require_yield=flags["require_yield"],
            require_crushing=flags["require_crushing"],
            require_tightening=flags["require_tightening"],
        )
    except DomainError as exc:
        raise InvalidEnvelopeError(exc.code, str(exc)) from exc


def _edge_distance_to_mapping(edge: FastenerEdgeDistance) -> dict[str, object]:
    return {
        "layer_id": edge.layer_id,
        "edge_distance": quantity_to_mapping(edge.edge_distance),
        "edge_normal_angle": (
            None
            if edge.edge_normal_angle is None
            else quantity_to_mapping(edge.edge_normal_angle)
        ),
    }


def _edge_distance_from_mapping(
    value: object,
    label: str,
    *,
    schema_version: int,
) -> FastenerEdgeDistance:
    data = _require_mapping(value, label)
    if schema_version <= SCHEMA_VERSION_V7:
        _require_exact_keys(data, EDGE_DISTANCE_KEYS_V6_V7, label)
        edge_normal_angle = None
    else:
        _require_exact_keys(data, EDGE_DISTANCE_KEYS, label)
        edge_normal_angle = _optional_quantity_from_mapping(
            data["edge_normal_angle"],
            f"{label}.edge_normal_angle",
        )
    try:
        return FastenerEdgeDistance(
            layer_id=_require_str(data["layer_id"], f"{label}.layer_id"),
            edge_distance=quantity_from_mapping(
                data["edge_distance"],
                f"{label}.edge_distance",
            ),
            edge_normal_angle=edge_normal_angle,
        )
    except DomainError as exc:
        raise InvalidEnvelopeError(exc.code, str(exc)) from exc


def _edge_distances_from_mapping(
    value: object,
    label: str,
    *,
    schema_version: int,
) -> tuple[FastenerEdgeDistance, ...]:
    items = _require_list(value, label)
    return tuple(
        _edge_distance_from_mapping(
            item,
            f"{label}[{index}]",
            schema_version=schema_version,
        )
        for index, item in enumerate(items)
    )


def _fastener_assessment_from_mapping(
    value: object,
    label: str,
    *,
    schema_version: int,
) -> FastenerAssessmentDefinition:
    data = _require_mapping(value, label)
    # Schema 3 and 4 reject thread_minor_area and edge_distances. Schema 5
    # rejects edge_distances. Absence migrates to None and (). The area is
    # not derived from diameter or legacy data.
    fastener_keys: tuple[str, ...]
    if schema_version in {SCHEMA_VERSION_V3, SCHEMA_VERSION_V4}:
        fastener_keys = FASTENER_ASSESSMENT_KEYS_V3_V4
    elif schema_version == SCHEMA_VERSION_V5:
        fastener_keys = FASTENER_ASSESSMENT_KEYS_V5
    elif schema_version <= SCHEMA_VERSION_V9:
        fastener_keys = FASTENER_ASSESSMENT_KEYS_V6_V9
    elif schema_version <= SCHEMA_VERSION_V11:
        fastener_keys = FASTENER_ASSESSMENT_KEYS_V10_V11
    else:
        fastener_keys = FASTENER_ASSESSMENT_KEYS
    _require_exact_keys(data, fastener_keys, label)
    plane_values = _require_list(data["shear_planes"], f"{label}.shear_planes")
    if schema_version in {SCHEMA_VERSION_V3, SCHEMA_VERSION_V4}:
        thread_minor_area = None
        edge_distances: tuple[FastenerEdgeDistance, ...] = ()
    elif schema_version == SCHEMA_VERSION_V5:
        thread_minor_area = _optional_quantity_from_mapping(
            data["thread_minor_area"],
            f"{label}.thread_minor_area",
        )
        edge_distances = ()
    else:
        thread_minor_area = _optional_quantity_from_mapping(
            data["thread_minor_area"],
            f"{label}.thread_minor_area",
        )
        edge_distances = _edge_distances_from_mapping(
            data["edge_distances"],
            f"{label}.edge_distances",
            schema_version=schema_version,
        )
    # ``.get`` is safe: the exact-key check above already rejected a record
    # that omits a field of its own schema.
    load_fraction = data.get("joint_load_fraction")
    try:
        return FastenerAssessmentDefinition(
            fastener_id=_require_str(data["fastener_id"], f"{label}.fastener_id"),
            kind=_enum_from_text(data["kind"], FastenerKind, f"{label}.kind"),
            material_family=_enum_from_text(
                data["material_family"],
                MaterialFamily,
                f"{label}.material_family",
            ),
            material_designation=_require_str(
                data["material_designation"],
                f"{label}.material_designation",
            ),
            product_form=_require_str(data["product_form"], f"{label}.product_form"),
            condition=_require_str(data["condition"], f"{label}.condition"),
            direction=_require_str(data["direction"], f"{label}.direction"),
            diameter=quantity_from_mapping(data["diameter"], f"{label}.diameter"),
            shear_planes=tuple(
                _fastener_shear_plane_from_mapping(item, f"{label}.shear_planes[{index}]")
                for index, item in enumerate(plane_values)
            ),
            thread_minor_area=thread_minor_area,
            edge_distances=edge_distances,
            hole_diameter=_optional_quantity_from_mapping(
                data.get("hole_diameter"), f"{label}.hole_diameter"
            ),
            thread_tensile_area=_optional_quantity_from_mapping(
                data.get("thread_tensile_area"), f"{label}.thread_tensile_area"
            ),
            preload_max=_optional_quantity_from_mapping(
                data.get("preload_max"), f"{label}.preload_max"
            ),
            joint_load_fraction=(
                None
                if load_fraction is None
                else _require_finite_json_number(
                    load_fraction, f"{label}.joint_load_fraction"
                )
            ),
            preload=_preload_from_mapping(data.get("preload"), f"{label}.preload"),
        )
    except DomainError as exc:
        raise InvalidEnvelopeError(exc.code, str(exc)) from exc


def _optional_quantity_to_mapping(quantity: Quantity | None) -> dict[str, object] | None:
    if quantity is None:
        return None
    return quantity_to_mapping(quantity)


def _net_section_to_mapping(item: NetSectionDefinition) -> dict[str, object]:
    return {
        "layer_id": item.layer_id,
        "geometry": item.geometry.value,
        "tension_source": item.tension_source.value,
        "reduction_source": item.reduction_source.value,
        "gross_width": _optional_quantity_to_mapping(item.gross_width),
        "holes_in_row": item.holes_in_row,
        "net_area": _optional_quantity_to_mapping(item.net_area),
        "tension_direction_angle": _optional_quantity_to_mapping(item.tension_direction_angle),
        "tension_load": _optional_quantity_to_mapping(item.tension_load),
        "reduction_factor": item.reduction_factor,
    }


def _net_section_from_mapping(value: object, label: str) -> NetSectionDefinition:
    data = _require_mapping(value, label)
    _require_exact_keys(data, NET_SECTION_KEYS, label)
    try:
        return NetSectionDefinition(
            layer_id=_require_str(data["layer_id"], f"{label}.layer_id"),
            geometry=_enum_from_text(
                data["geometry"],
                NetSectionGeometry,
                f"{label}.geometry",
            ),
            tension_source=_enum_from_text(
                data["tension_source"],
                NetSectionTensionSource,
                f"{label}.tension_source",
            ),
            reduction_source=_enum_from_text(
                data["reduction_source"],
                NetSectionReductionSource,
                f"{label}.reduction_source",
            ),
            gross_width=_optional_quantity_from_mapping(
                data["gross_width"],
                f"{label}.gross_width",
            ),
            holes_in_row=data["holes_in_row"],  # type: ignore[arg-type]
            net_area=_optional_quantity_from_mapping(
                data["net_area"],
                f"{label}.net_area",
            ),
            tension_direction_angle=_optional_quantity_from_mapping(
                data["tension_direction_angle"],
                f"{label}.tension_direction_angle",
            ),
            tension_load=_optional_quantity_from_mapping(
                data["tension_load"],
                f"{label}.tension_load",
            ),
            reduction_factor=data["reduction_factor"],  # type: ignore[arg-type]
        )
    except DomainError as exc:
        raise InvalidEnvelopeError(exc.code, str(exc)) from exc


def _net_sections_from_mapping(value: object, label: str) -> tuple[NetSectionDefinition, ...]:
    items = _require_list(value, label)
    return tuple(
        _net_section_from_mapping(item, f"{label}[{index}]")
        for index, item in enumerate(items)
    )


def _heel_axis_to_mapping(item: HeelAxisDefinition) -> dict[str, object]:
    return {
        "axis_id": item.axis_id,
        "x": quantity_to_mapping(item.x),
        "y": quantity_to_mapping(item.y),
        "direction_angle": quantity_to_mapping(item.direction_angle),
    }


def _heel_axis_from_mapping(value: object, label: str) -> HeelAxisDefinition:
    data = _require_mapping(value, label)
    _require_exact_keys(data, HEEL_AXIS_KEYS, label)
    try:
        return HeelAxisDefinition(
            axis_id=_require_str(data["axis_id"], f"{label}.axis_id"),
            x=quantity_from_mapping(data["x"], f"{label}.x"),
            y=quantity_from_mapping(data["y"], f"{label}.y"),
            direction_angle=quantity_from_mapping(
                data["direction_angle"], f"{label}.direction_angle"
            ),
        )
    except DomainError as exc:
        raise InvalidEnvelopeError(exc.code, str(exc)) from exc


def _fastener_tension_from_mapping(value: object, label: str) -> FastenerTensionDefinition:
    data = _require_mapping(value, label)
    _require_exact_keys(data, FASTENER_TENSION_KEYS, label)
    try:
        return FastenerTensionDefinition(
            fastener_id=_require_str(data["fastener_id"], f"{label}.fastener_id"),
            tension=quantity_from_mapping(data["tension"], f"{label}.tension"),
        )
    except DomainError as exc:
        raise InvalidEnvelopeError(exc.code, str(exc)) from exc


def _net_section_tension_from_mapping(
    value: object, label: str
) -> NetSectionTensionDefinition:
    data = _require_mapping(value, label)
    _require_exact_keys(data, NET_SECTION_TENSION_KEYS, label)
    try:
        return NetSectionTensionDefinition(
            layer_id=_require_str(data["layer_id"], f"{label}.layer_id"),
            tension=quantity_from_mapping(data["tension"], f"{label}.tension"),
        )
    except DomainError as exc:
        raise InvalidEnvelopeError(exc.code, str(exc)) from exc


def _load_case_keys(schema_version: int) -> tuple[str, ...]:
    if schema_version == SCHEMA_VERSION_V9:
        return LOAD_CASE_KEYS_V9
    if schema_version == SCHEMA_VERSION_V10:
        return LOAD_CASE_KEYS_V10
    return LOAD_CASE_KEYS


def _out_of_plane_from_mapping(value: object, label: str) -> OutOfPlaneLoadDefinition | None:
    if value is None:
        return None
    data = _require_mapping(value, label)
    _require_exact_keys(data, OUT_OF_PLANE_KEYS, label)
    try:
        return OutOfPlaneLoadDefinition(
            fz=quantity_from_mapping(data["fz"], f"{label}.fz"),
            mx=quantity_from_mapping(data["mx"], f"{label}.mx"),
            my=quantity_from_mapping(data["my"], f"{label}.my"),
        )
    except DomainError as exc:
        raise InvalidEnvelopeError(exc.code, str(exc)) from exc


def _assessment_input_to_mapping(
    assessment: MetalJointAssessmentInput | None,
) -> dict[str, object] | None:
    if assessment is None:
        return None
    return {
        "members": [_member_to_mapping(item) for item in assessment.members],
        "stack_layers": [_stack_layer_to_mapping(item) for item in assessment.stack_layers],
        "shear_planes": [_shear_plane_to_mapping(item) for item in assessment.shear_planes],
        "fasteners": [
            _fastener_assessment_to_mapping(item) for item in assessment.fasteners
        ],
        "design_temperature": _optional_quantity_to_mapping(assessment.design_temperature),
        "net_sections": [_net_section_to_mapping(item) for item in assessment.net_sections],
        "heel_axes": [_heel_axis_to_mapping(item) for item in assessment.heel_axes],
        "preloaded_joint": _preloaded_joint_to_mapping(assessment.preloaded_joint),
    }


def _assessment_input_from_mapping(
    value: object,
    *,
    schema_version: int,
) -> MetalJointAssessmentInput | None:
    if value is None:
        return None
    data = _require_mapping(value, "assessment_input")
    if schema_version <= SCHEMA_VERSION_V7:
        _require_exact_keys(data, ASSESSMENT_INPUT_KEYS_THROUGH_V7, "assessment_input")
        net_sections: tuple[NetSectionDefinition, ...] = ()
    else:
        input_keys: tuple[str, ...] = ASSESSMENT_INPUT_KEYS
        if schema_version <= SCHEMA_VERSION_V9:
            input_keys = ASSESSMENT_INPUT_KEYS_V8_V9
        elif schema_version <= SCHEMA_VERSION_V11:
            input_keys = ASSESSMENT_INPUT_KEYS_V10_V11
        _require_exact_keys(data, input_keys, "assessment_input")
        net_sections = _net_sections_from_mapping(
            data["net_sections"],
            "assessment_input.net_sections",
        )
    member_values = _require_list(data["members"], "assessment_input.members")
    layer_values = _require_list(data["stack_layers"], "assessment_input.stack_layers")
    plane_values = _require_list(data["shear_planes"], "assessment_input.shear_planes")
    fastener_values = _require_list(data["fasteners"], "assessment_input.fasteners")
    try:
        return MetalJointAssessmentInput(
            members=tuple(
                _member_from_mapping(item, f"assessment_input.members[{index}]")
                for index, item in enumerate(member_values)
            ),
            stack_layers=tuple(
                _stack_layer_from_mapping(item, f"assessment_input.stack_layers[{index}]")
                for index, item in enumerate(layer_values)
            ),
            shear_planes=tuple(
                _shear_plane_from_mapping(item, f"assessment_input.shear_planes[{index}]")
                for index, item in enumerate(plane_values)
            ),
            fasteners=tuple(
                _fastener_assessment_from_mapping(
                    item,
                    f"assessment_input.fasteners[{index}]",
                    schema_version=schema_version,
                )
                for index, item in enumerate(fastener_values)
            ),
            design_temperature=_optional_quantity_from_mapping(
                data["design_temperature"],
                "assessment_input.design_temperature",
            ),
            net_sections=net_sections,
            heel_axes=tuple(
                _heel_axis_from_mapping(item, f"assessment_input.heel_axes[{index}]")
                for index, item in enumerate(
                    _require_list(data.get("heel_axes", []), "assessment_input.heel_axes")
                )
            ),
            # Schemas before 12 state no factor, so every factor stays missing.
            preloaded_joint=(
                _preloaded_joint_from_mapping(
                    data["preloaded_joint"], "assessment_input.preloaded_joint"
                )
                if schema_version > SCHEMA_VERSION_V11
                else DEFAULT_PRELOADED_JOINT_SETTINGS
            ),
        )
    except DomainError as exc:
        raise InvalidEnvelopeError(exc.code, str(exc)) from exc


def _snapshot_to_mapping(snapshot: EmbeddedAllowableSnapshot) -> dict[str, object]:
    allowables = [_allowable_to_mapping(item) for item in snapshot.allowables]
    hashed_payload = {
        "library_id": snapshot.library_id,
        "library_revision": snapshot.library_revision,
        "allowables": allowables,
    }
    # content_sha256 is a deterministic integrity check of frozen claims.
    # Equality of this digest is not proof of approval or authorship.
    return {
        "snapshot_id": snapshot.snapshot_id,
        "library_id": snapshot.library_id,
        "library_revision": snapshot.library_revision,
        "content_sha256": _snapshot_content_sha256(hashed_payload),
        "allowables": allowables,
    }


def _canonical_schema3_range(value: object, label: str) -> dict[str, object] | None:
    if value is None:
        return None
    return _quantity_range_to_mapping(_quantity_range_from_mapping(value, label))


def _canonical_schema3_applicability_mapping(value: object, label: str) -> dict[str, object]:
    """Rebuild schema-3 applicability in 1.10 key order for the snapshot hash.

    Statistical basis and joint configuration stay the authored strings.
    Migration runs only after the digest matches.
    """

    data = _require_mapping(value, label)
    _require_exact_keys(data, APPLICABILITY_KEYS_V3, label)
    material_family = _optional_enum_from_text(
        data["material_family"],
        MaterialFamily,
        f"{label}.material_family",
    )
    fastener_kind = _optional_enum_from_text(
        data["fastener_kind"],
        FastenerKind,
        f"{label}.fastener_kind",
    )
    # Only shape and canonical order matter for the digest. Domain rules
    # (blank text, duplicates, mapping) run after the digest has matched.
    material_designation = _require_str_or_none(
        data["material_designation"],
        f"{label}.material_designation",
    )
    product_form = _require_str_or_none(data["product_form"], f"{label}.product_form")
    condition = _require_str_or_none(data["condition"], f"{label}.condition")
    direction = _require_str_or_none(data["direction"], f"{label}.direction")
    statistical_basis = _require_str_or_none(
        data["statistical_basis"],
        f"{label}.statistical_basis",
    )
    joint_configuration = _require_str(
        data["joint_configuration"],
        f"{label}.joint_configuration",
    )
    limitations = _require_string_tuple(data["limitations"], f"{label}.limitations")
    return {
        "material_family": None if material_family is None else material_family.value,
        "fastener_kind": None if fastener_kind is None else fastener_kind.value,
        "material_designation": material_designation,
        "product_form": product_form,
        "condition": condition,
        "direction": direction,
        "thickness_range": _canonical_schema3_range(
            data["thickness_range"],
            f"{label}.thickness_range",
        ),
        "temperature_range": _canonical_schema3_range(
            data["temperature_range"],
            f"{label}.temperature_range",
        ),
        "statistical_basis": statistical_basis,
        "joint_configuration": joint_configuration,
        "limitations": list(limitations),
    }


def _canonical_schema3_allowable_mapping(value: object, label: str) -> dict[str, object]:
    data = _require_mapping(value, label)
    _require_exact_keys(data, ALLOWABLE_KEYS, label)
    property_name = _enum_from_text(data["property"], AllowableProperty, f"{label}.property")
    basis = _enum_from_text(data["basis"], AllowableBasis, f"{label}.basis")
    quantity = quantity_from_mapping(data["value"], f"{label}.value")
    applicability = _canonical_schema3_applicability_mapping(
        data["applicability"],
        f"{label}.applicability",
    )
    source = _source_to_mapping(_source_from_mapping(data["source"], f"{label}.source"))
    allowable_id = _require_str(data["allowable_id"], f"{label}.allowable_id")
    return {
        "allowable_id": allowable_id,
        "property": property_name.value,
        "basis": basis.value,
        "value": quantity_to_mapping(quantity),
        "applicability": applicability,
        "source": source,
    }


def _migrate_schema3_statistical_basis(value: object, label: str) -> StatisticalBasis | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise InvalidEnvelopeError("INVALID_TYPE", f"{label} must be a string or null.")
    mapped = _SCHEMA3_STATISTICAL_BASIS.get(value)
    if mapped is None:
        raise InvalidEnvelopeError(
            "UNMAPPABLE_STATISTICAL_BASIS",
            f"{label} {value!r} cannot be mapped to a StatisticalBasis.",
        )
    return mapped


def _migrate_schema3_joint_configuration(value: object, label: str) -> JointConfiguration:
    if not isinstance(value, str):
        raise InvalidEnvelopeError("INVALID_TYPE", f"{label} must be a string.")
    mapped = _SCHEMA3_JOINT_CONFIGURATION.get(value)
    if mapped is None:
        raise InvalidEnvelopeError(
            "UNMAPPABLE_JOINT_CONFIGURATION",
            f"{label} {value!r} cannot be mapped to a JointConfiguration.",
        )
    return mapped


def _applicability_from_schema3_mapping(value: object, label: str) -> AllowableApplicability:
    data = _require_mapping(value, label)
    _require_exact_keys(data, APPLICABILITY_KEYS_V3, label)
    try:
        return AllowableApplicability(
            material_family=_optional_enum_from_text(
                data["material_family"],
                MaterialFamily,
                f"{label}.material_family",
            ),
            fastener_kind=_optional_enum_from_text(
                data["fastener_kind"],
                FastenerKind,
                f"{label}.fastener_kind",
            ),
            material_designation=_require_str_or_none(
                data["material_designation"],
                f"{label}.material_designation",
            ),
            product_form=_require_str_or_none(data["product_form"], f"{label}.product_form"),
            condition=_require_str_or_none(data["condition"], f"{label}.condition"),
            direction=_require_str_or_none(data["direction"], f"{label}.direction"),
            thickness_range=_optional_quantity_range_from_mapping(
                data["thickness_range"],
                f"{label}.thickness_range",
            ),
            diameter_range=None,
            edge_distance_ratio=None,
            temperature_range=_optional_quantity_range_from_mapping(
                data["temperature_range"],
                f"{label}.temperature_range",
            ),
            statistical_basis=_migrate_schema3_statistical_basis(
                data["statistical_basis"],
                f"{label}.statistical_basis",
            ),
            joint_configuration=_migrate_schema3_joint_configuration(
                data["joint_configuration"],
                f"{label}.joint_configuration",
            ),
            limitations=_require_string_tuple(data["limitations"], f"{label}.limitations"),
        )
    except DomainError as exc:
        raise InvalidEnvelopeError(exc.code, str(exc)) from exc


def _allowable_from_schema3_mapping(value: object, label: str) -> AllowableDefinition:
    data = _require_mapping(value, label)
    _require_exact_keys(data, ALLOWABLE_KEYS, label)
    try:
        return AllowableDefinition(
            allowable_id=_require_str(data["allowable_id"], f"{label}.allowable_id"),
            property=_enum_from_text(data["property"], AllowableProperty, f"{label}.property"),
            basis=_enum_from_text(data["basis"], AllowableBasis, f"{label}.basis"),
            value=quantity_from_mapping(data["value"], f"{label}.value"),
            applicability=_applicability_from_schema3_mapping(
                data["applicability"],
                f"{label}.applicability",
            ),
            source=_source_from_mapping(data["source"], f"{label}.source"),
        )
    except DomainError as exc:
        raise InvalidEnvelopeError(exc.code, str(exc)) from exc


def _snapshot_from_schema3_mapping(value: object, label: str) -> EmbeddedAllowableSnapshot:
    data = _require_mapping(value, label)
    _require_exact_keys(data, SNAPSHOT_KEYS, label)
    library_id = _require_str(data["library_id"], f"{label}.library_id")
    library_revision = _require_str(data["library_revision"], f"{label}.library_revision")
    allowables_value = _require_list(data["allowables"], f"{label}.allowables")
    digest = _require_content_sha256(data["content_sha256"], f"{label}.content_sha256")
    # Schema 3 stored content_sha256 over the 1.10 key set. Hashing the
    # migrated schema-4 mapping would reject every valid schema-3 file,
    # and hashing raw text would make key order part of the digest.
    canonical_allowables = [
        _canonical_schema3_allowable_mapping(item, f"{label}.allowables[{index}]")
        for index, item in enumerate(allowables_value)
    ]
    expected = _snapshot_content_sha256(
        {
            "library_id": library_id,
            "library_revision": library_revision,
            "allowables": canonical_allowables,
        }
    )
    if digest != expected:
        raise InvalidEnvelopeError(
            "EMBEDDED_SNAPSHOT_HASH_MISMATCH",
            f"{label}.content_sha256 does not match the frozen snapshot content.",
        )
    allowables = tuple(
        _allowable_from_schema3_mapping(item, f"{label}.allowables[{index}]")
        for index, item in enumerate(allowables_value)
    )
    try:
        return EmbeddedAllowableSnapshot(
            snapshot_id=_require_str(data["snapshot_id"], f"{label}.snapshot_id"),
            library_id=library_id,
            library_revision=library_revision,
            allowables=allowables,
        )
    except DomainError as exc:
        raise InvalidEnvelopeError(exc.code, str(exc)) from exc


def _snapshot_from_verified_allowables(
    data: Mapping[str, object],
    label: str,
    allowables: tuple[AllowableDefinition, ...],
    hashed_allowables: list[dict[str, object]],
) -> EmbeddedAllowableSnapshot:
    library_id = _require_str(data["library_id"], f"{label}.library_id")
    library_revision = _require_str(data["library_revision"], f"{label}.library_revision")
    digest = _require_content_sha256(data["content_sha256"], f"{label}.content_sha256")
    expected = _snapshot_content_sha256(
        {
            "library_id": library_id,
            "library_revision": library_revision,
            "allowables": hashed_allowables,
        }
    )
    if digest != expected:
        raise InvalidEnvelopeError(
            "EMBEDDED_SNAPSHOT_HASH_MISMATCH",
            f"{label}.content_sha256 does not match the frozen snapshot content.",
        )
    try:
        return EmbeddedAllowableSnapshot(
            snapshot_id=_require_str(data["snapshot_id"], f"{label}.snapshot_id"),
            library_id=library_id,
            library_revision=library_revision,
            allowables=allowables,
        )
    except DomainError as exc:
        raise InvalidEnvelopeError(exc.code, str(exc)) from exc


def _snapshot_from_schema45_mapping(value: object, label: str) -> EmbeddedAllowableSnapshot:
    """Verify schema 4 and 5 over their applicability keys, then migrate e/D.

    Hashing the schema-6 mapping would add ``edge_distance_ratio`` and
    reject every valid schema-4 and schema-5 file. The migrated claim stores
    ``edge_distance_ratio = None``.
    """

    data = _require_mapping(value, label)
    _require_exact_keys(data, SNAPSHOT_KEYS, label)
    allowables_value = _require_list(data["allowables"], f"{label}.allowables")
    allowables = tuple(
        _allowable_from_mapping(
            item,
            f"{label}.allowables[{index}]",
            applicability_keys=APPLICABILITY_KEYS_V4_V5,
        )
        for index, item in enumerate(allowables_value)
    )
    hashed_allowables = [_allowable_to_schema45_mapping(item) for item in allowables]
    return _snapshot_from_verified_allowables(data, label, allowables, hashed_allowables)


def _snapshot_from_current_mapping(value: object, label: str) -> EmbeddedAllowableSnapshot:
    data = _require_mapping(value, label)
    _require_exact_keys(data, SNAPSHOT_KEYS, label)
    allowables_value = _require_list(data["allowables"], f"{label}.allowables")
    allowables = tuple(
        _allowable_from_mapping(item, f"{label}.allowables[{index}]")
        for index, item in enumerate(allowables_value)
    )
    hashed_allowables = [_allowable_to_mapping(item) for item in allowables]
    return _snapshot_from_verified_allowables(data, label, allowables, hashed_allowables)


def _snapshot_from_mapping(
    value: object,
    label: str,
    *,
    schema_version: int,
) -> EmbeddedAllowableSnapshot:
    if schema_version == SCHEMA_VERSION_V3:
        return _snapshot_from_schema3_mapping(value, label)
    if schema_version in {SCHEMA_VERSION_V4, SCHEMA_VERSION_V5}:
        return _snapshot_from_schema45_mapping(value, label)
    return _snapshot_from_current_mapping(value, label)


def _snapshots_from_mapping(
    value: object,
    *,
    schema_version: int,
) -> tuple[EmbeddedAllowableSnapshot, ...]:
    items = _require_list(value, "embedded_library_snapshots")
    return tuple(
        _snapshot_from_mapping(
            item,
            f"embedded_library_snapshots[{index}]",
            schema_version=schema_version,
        )
        for index, item in enumerate(items)
    )


def _require_combination_factor(value: object, label: str) -> float:
    if isinstance(value, bool) or type(value) is not float:
        raise InvalidEnvelopeError(
            "INVALID_COMBINATION_FACTOR",
            f"{label} must be a JSON number written as a non-integer float.",
        )
    if not math.isfinite(value) or value == 0.0:
        raise InvalidEnvelopeError(
            "INVALID_COMBINATION_FACTOR",
            f"{label} must be finite and non-zero.",
        )
    return value


def _force_from_mapping(value: object, label: str) -> PlanarForceDefinition:
    item = _require_mapping(value, label)
    _require_exact_keys(item, FORCE_DEFINITION_KEYS, label)
    try:
        return PlanarForceDefinition(
            load_id=_require_str(item["load_id"], f"{label}.load_id"),
            fx=quantity_from_mapping(item["fx"], f"{label}.fx"),
            fy=quantity_from_mapping(item["fy"], f"{label}.fy"),
            x=quantity_from_mapping(item["x"], f"{label}.x"),
            y=quantity_from_mapping(item["y"], f"{label}.y"),
        )
    except DomainError as exc:
        raise InvalidEnvelopeError(exc.code, str(exc)) from exc


def _moment_from_mapping(value: object, label: str) -> FreeMomentDefinition:
    item = _require_mapping(value, label)
    _require_exact_keys(item, FREE_MOMENT_DEFINITION_KEYS, label)
    try:
        return FreeMomentDefinition(
            load_id=_require_str(item["load_id"], f"{label}.load_id"),
            mz=quantity_from_mapping(item["mz"], f"{label}.mz"),
        )
    except DomainError as exc:
        raise InvalidEnvelopeError(exc.code, str(exc)) from exc


def _force_to_mapping(item: PlanarForceDefinition) -> dict[str, object]:
    return {
        "load_id": item.load_id,
        "fx": quantity_to_mapping(item.fx),
        "fy": quantity_to_mapping(item.fy),
        "x": quantity_to_mapping(item.x),
        "y": quantity_to_mapping(item.y),
    }


def _moment_to_mapping(item: FreeMomentDefinition) -> dict[str, object]:
    return {"load_id": item.load_id, "mz": quantity_to_mapping(item.mz)}


def _load_case_from_mapping(
    value: object,
    label: str,
    *,
    schema_version: int,
) -> LoadCaseDefinition:
    data = _require_mapping(value, label)
    _require_exact_keys(data, _load_case_keys(schema_version), label)
    section_values = _require_list(
        data.get("net_section_tensions", []), f"{label}.net_section_tensions"
    )
    tension_values = _require_list(
        data.get("fastener_tensions", []), f"{label}.fastener_tensions"
    )
    force_values = _require_list(data["forces"], f"{label}.forces")
    moment_values = _require_list(data["free_moments"], f"{label}.free_moments")
    try:
        return LoadCaseDefinition(
            case_id=_require_str(data["case_id"], f"{label}.case_id"),
            title=_require_str(data["title"], f"{label}.title"),
            forces=tuple(
                _force_from_mapping(item, f"{label}.forces[{index}]")
                for index, item in enumerate(force_values)
            ),
            free_moments=tuple(
                _moment_from_mapping(item, f"{label}.free_moments[{index}]")
                for index, item in enumerate(moment_values)
            ),
            design_temperature=_optional_quantity_from_mapping(
                data["design_temperature"],
                f"{label}.design_temperature",
            ),
            fastener_tensions=tuple(
                _fastener_tension_from_mapping(item, f"{label}.fastener_tensions[{index}]")
                for index, item in enumerate(tension_values)
            ),
            out_of_plane=_out_of_plane_from_mapping(
                data.get("out_of_plane"), f"{label}.out_of_plane"
            ),
            net_section_tensions=tuple(
                _net_section_tension_from_mapping(
                    item, f"{label}.net_section_tensions[{index}]"
                )
                for index, item in enumerate(section_values)
            ),
        )
    except DomainError as exc:
        raise InvalidEnvelopeError(exc.code, str(exc)) from exc


def _load_cases_from_mapping(
    value: object,
    *,
    schema_version: int,
) -> tuple[LoadCaseDefinition, ...]:
    items = _require_list(value, "load_cases")
    return tuple(
        _load_case_from_mapping(item, f"load_cases[{index}]", schema_version=schema_version)
        for index, item in enumerate(items)
    )


def _combination_term_from_mapping(value: object, label: str) -> LoadCombinationTerm:
    data = _require_mapping(value, label)
    _require_exact_keys(data, LOAD_COMBINATION_TERM_KEYS, label)
    try:
        return LoadCombinationTerm(
            case_id=_require_str(data["case_id"], f"{label}.case_id"),
            factor=_require_combination_factor(data["factor"], f"{label}.factor"),
        )
    except DomainError as exc:
        raise InvalidEnvelopeError(exc.code, str(exc)) from exc


def _load_combination_from_mapping(value: object, label: str) -> LoadCombinationDefinition:
    data = _require_mapping(value, label)
    _require_exact_keys(data, LOAD_COMBINATION_KEYS, label)
    term_values = _require_list(data["terms"], f"{label}.terms")
    try:
        return LoadCombinationDefinition(
            combination_id=_require_str(data["combination_id"], f"{label}.combination_id"),
            title=_require_str(data["title"], f"{label}.title"),
            terms=tuple(
                _combination_term_from_mapping(item, f"{label}.terms[{index}]")
                for index, item in enumerate(term_values)
            ),
            design_temperature=_optional_quantity_from_mapping(
                data["design_temperature"],
                f"{label}.design_temperature",
            ),
        )
    except DomainError as exc:
        raise InvalidEnvelopeError(exc.code, str(exc)) from exc


def _load_combinations_from_mapping(value: object) -> tuple[LoadCombinationDefinition, ...]:
    items = _require_list(value, "load_combinations")
    return tuple(
        _load_combination_from_mapping(item, f"load_combinations[{index}]")
        for index, item in enumerate(items)
    )


def _load_case_to_mapping(case: LoadCaseDefinition) -> dict[str, object]:
    return {
        "case_id": case.case_id,
        "title": case.title,
        "forces": [_force_to_mapping(item) for item in case.forces],
        "free_moments": [_moment_to_mapping(item) for item in case.free_moments],
        "design_temperature": (
            None
            if case.design_temperature is None
            else quantity_to_mapping(case.design_temperature)
        ),
        "fastener_tensions": [
            {"fastener_id": item.fastener_id, "tension": quantity_to_mapping(item.tension)}
            for item in case.fastener_tensions
        ],
        "out_of_plane": (
            None
            if case.out_of_plane is None
            else {
                "fz": quantity_to_mapping(case.out_of_plane.fz),
                "mx": quantity_to_mapping(case.out_of_plane.mx),
                "my": quantity_to_mapping(case.out_of_plane.my),
            }
        ),
        "net_section_tensions": [
            {"layer_id": item.layer_id, "tension": quantity_to_mapping(item.tension)}
            for item in case.net_section_tensions
        ],
    }


def _load_combination_to_mapping(combination: LoadCombinationDefinition) -> dict[str, object]:
    return {
        "combination_id": combination.combination_id,
        "title": combination.title,
        "terms": [
            {"case_id": term.case_id, "factor": term.factor} for term in combination.terms
        ],
        "design_temperature": (
            None
            if combination.design_temperature is None
            else quantity_to_mapping(combination.design_temperature)
        ),
    }


def _envelope_from_document(document: ProjectDocument) -> dict[str, object]:
    return {
        "format": FORMAT_ID,
        "schema_version": SCHEMA_VERSION,
        "application_version": APPLICATION_VERSION,
        "project": _project_to_mapping(document.project),
        "input_revision": document.input_revision,
        "embedded_library_snapshots": [
            _snapshot_to_mapping(item) for item in document.embedded_library_snapshots
        ],
        "analysis_settings": _analysis_settings_to_mapping(document.analysis_settings),
        "assessment_settings": _assessment_settings_to_mapping(document.assessment_settings),
        "analysis_input": _analysis_input_to_mapping(document.analysis_input),
        "load_cases": [_load_case_to_mapping(item) for item in document.load_cases],
        "load_combinations": [
            _load_combination_to_mapping(item) for item in document.load_combinations
        ],
        "assessment_input": _assessment_input_to_mapping(document.assessment_input),
        "legacy_import": _legacy_import_to_mapping(document.legacy_import),
    }


@dataclass(frozen=True, slots=True)
class LibrarySnapshotIdentity:
    """Library revision and digest of one embedded snapshot."""

    snapshot_id: str
    library_id: str
    library_revision: str
    content_sha256: str


@dataclass(frozen=True, slots=True)
class AssessmentIdentity:
    """What a strength result depends on, beyond the force-distribution input."""

    assessment_hash: str
    snapshots: tuple[LibrarySnapshotIdentity, ...]


def assessment_identity(document: ProjectDocument) -> AssessmentIdentity:
    """Hash every authored input of the assessment, allowables included.

    ``input_hash`` of a force bundle covers only the force distribution. Two
    projects with different allowables therefore share it. This digest is
    over the canonical project mapping without the application version, the
    revision counter and the descriptive project fields, which do not change
    a number.
    """

    envelope = _envelope_from_document(document)
    payload = {
        key: value
        for key, value in envelope.items()
        if key not in {"application_version", "input_revision", "project", "legacy_import"}
    }
    snapshots = tuple(
        LibrarySnapshotIdentity(
            snapshot_id=item.snapshot_id,
            library_id=item.library_id,
            library_revision=item.library_revision,
            content_sha256=str(_snapshot_to_mapping(item)["content_sha256"]),
        )
        for item in document.embedded_library_snapshots
    )
    digest = hashlib.sha256(_compact_json(payload).encode("utf-8")).hexdigest()
    return AssessmentIdentity(assessment_hash=digest, snapshots=snapshots)


def dumps_nytx(document: ProjectDocument) -> str:
    """Serialize a document to canonical UTF-8 JSON text with a trailing newline."""

    return (
        json.dumps(
            _envelope_from_document(document),
            ensure_ascii=False,
            allow_nan=False,
            indent=2,
        )
        + "\n"
    )


def loads_nytx(text: str) -> ProjectDocument:
    """Parse canonical envelope JSON into domain objects."""

    try:
        parsed: object = json.loads(text)
    except json.JSONDecodeError as exc:
        raise NytxJsonError("INVALID_JSON", f"Document is not valid JSON: {exc.msg}.") from exc
    data = _require_mapping(parsed, "envelope")
    missing_identity = [key for key in ("format", "schema_version") if key not in data]
    if missing_identity:
        raise InvalidEnvelopeError(
            "MISSING_FIELD",
            f"envelope missing required field(s): {', '.join(missing_identity)}.",
        )
    format_id = data["format"]
    if format_id != FORMAT_ID:
        raise InvalidEnvelopeError(
            "INVALID_FORMAT",
            f"Unsupported format {format_id!r}; expected {FORMAT_ID!r}.",
        )
    schema_version = _require_int(data["schema_version"], "schema_version")
    if schema_version not in _SUPPORTED_READ_SCHEMA_VERSIONS:
        raise UnsupportedSchemaError(
            "UNSUPPORTED_SCHEMA_VERSION",
            (
                f"Schema version {schema_version} is not supported; "
                f"this build reads versions {SCHEMA_VERSION_V1}, "
                f"{SCHEMA_VERSION_V2}, {SCHEMA_VERSION_V3}, "
                f"{SCHEMA_VERSION_V4}, {SCHEMA_VERSION_V5}, "
                f"{SCHEMA_VERSION_V6}, {SCHEMA_VERSION_V7}, "
                f"{SCHEMA_VERSION_V8}, {SCHEMA_VERSION_V9}, "
                f"{SCHEMA_VERSION_V10}, {SCHEMA_VERSION_V11} and {SCHEMA_VERSION}."
            ),
        )
    if schema_version in {SCHEMA_VERSION_V1, SCHEMA_VERSION_V2}:
        _require_exact_keys(data, ENVELOPE_KEYS_V1_V2, "envelope")
    elif schema_version == SCHEMA_VERSION_V3:
        _require_exact_keys(data, ENVELOPE_KEYS_V3, "envelope")
    elif schema_version <= SCHEMA_VERSION_V8:
        _require_exact_keys(data, ENVELOPE_KEYS_V4_V8, "envelope")
    else:
        _require_exact_keys(data, ENVELOPE_KEYS, "envelope")
    _require_str(data["application_version"], "application_version")
    if schema_version in {SCHEMA_VERSION_V1, SCHEMA_VERSION_V2}:
        snapshots = _require_list(
            data["embedded_library_snapshots"],
            "embedded_library_snapshots",
        )
        if snapshots:
            raise InvalidEnvelopeError(
                "UNSUPPORTED_EMBEDDED_SNAPSHOTS",
                "This schema accepts only an empty embedded_library_snapshots array.",
            )
        assessment_input = None
        embedded_library_snapshots: tuple[EmbeddedAllowableSnapshot, ...] = ()
        assessment_settings = DEFAULT_ASSESSMENT_SETTINGS
    elif schema_version == SCHEMA_VERSION_V3:
        assessment_input = _assessment_input_from_mapping(
            data["assessment_input"],
            schema_version=SCHEMA_VERSION_V3,
        )
        embedded_library_snapshots = _snapshots_from_mapping(
            data["embedded_library_snapshots"],
            schema_version=SCHEMA_VERSION_V3,
        )
        assessment_settings = DEFAULT_ASSESSMENT_SETTINGS
    else:
        # Schema 4 through 8 share the envelope that ends at legacy_import.
        # Schema 9 adds load_cases and load_combinations after analysis_input.
        # Schema 7 adds check_set. Schema 8 adds shear_out_length_rule,
        # edge_normal_angle and net_sections. Schema 4 and 5 hash snapshots
        # over the schema-4/5 applicability keys. Schema 6 and later hash the
        # current allowable mapping. Fastener keys differ by schema.
        # Schemas 4-6 migrate check_set. Schemas 4-7 migrate the schema-8 fields.
        assessment_settings = _assessment_settings_from_mapping(
            data["assessment_settings"],
            schema_version=schema_version,
        )
        assessment_input = _assessment_input_from_mapping(
            data["assessment_input"],
            schema_version=schema_version,
        )
        embedded_library_snapshots = _snapshots_from_mapping(
            data["embedded_library_snapshots"],
            schema_version=schema_version,
        )
    analysis_input = _analysis_input_from_mapping(
        data["analysis_input"],
        schema_version=schema_version,
    )
    if schema_version <= SCHEMA_VERSION_V8:
        load_cases_migrated: tuple[LoadCaseDefinition, ...] = ()
        if analysis_input.forces or analysis_input.free_moments:
            try:
                load_cases_migrated = (
                    LoadCaseDefinition(
                        case_id="LC1",
                        title="",
                        forces=analysis_input.forces,
                        free_moments=analysis_input.free_moments,
                        design_temperature=None,
                    ),
                )
            except DomainError as exc:
                raise InvalidEnvelopeError(exc.code, str(exc)) from exc
            analysis_input = replace(analysis_input, forces=(), free_moments=())
        load_cases = load_cases_migrated
        load_combinations: tuple[LoadCombinationDefinition, ...] = ()
    else:
        load_cases = _load_cases_from_mapping(
            data["load_cases"], schema_version=schema_version
        )
        load_combinations = _load_combinations_from_mapping(data["load_combinations"])
    try:
        return ProjectDocument(
            project=_project_from_mapping(data["project"]),
            input_revision=_require_non_negative_int(data["input_revision"], "input_revision"),
            analysis_settings=_analysis_settings_from_mapping(data["analysis_settings"]),
            analysis_input=analysis_input,
            assessment_settings=assessment_settings,
            assessment_input=assessment_input,
            embedded_library_snapshots=embedded_library_snapshots,
            legacy_import=_legacy_import_from_mapping(data["legacy_import"]),
            load_cases=load_cases,
            load_combinations=load_combinations,
        )
    except DomainError as exc:
        raise InvalidEnvelopeError(exc.code, str(exc)) from exc


def _read_utf8(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        raise NytxJsonError(
            "INVALID_ENCODING",
            "Project file is not valid UTF-8.",
        ) from exc
    except OSError as exc:
        raise InvalidTargetError(
            "UNREADABLE_FILE",
            f"Cannot read project file: {exc.strerror}.",
        ) from exc


def load_nytx(path: Path) -> ProjectDocument:
    """Load and validate a project file from ``path``."""

    return loads_nytx(_read_utf8(path))


def _assert_nytx_target(path: Path) -> None:
    suffix = path.suffix.lower()
    if suffix == _NYT_SUFFIX:
        raise InvalidTargetError(
            "NYT_OVERWRITE_REFUSED",
            f"Refusing to write a .nyt path; save the project as {PROJECT_SUFFIX}.",
        )
    if suffix not in PROJECT_SUFFIXES:
        raise InvalidTargetError(
            "INVALID_TARGET_SUFFIX",
            f"Refusing target suffix {path.suffix!r}; use {PROJECT_SUFFIX}.",
        )
    if path.exists() and path.suffix.lower() == _NYT_SUFFIX:
        raise InvalidTargetError(
            "NYT_OVERWRITE_REFUSED",
            "Refusing to overwrite an existing .nyt file.",
        )


def save_nytx(document: ProjectDocument, path: Path) -> None:
    """Atomically write ``document`` to ``path``. Never overwrites ``.nyt``."""

    _assert_nytx_target(path)
    write_bytes_atomically(path, dumps_nytx(document).encode("utf-8"))
