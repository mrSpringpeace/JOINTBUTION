"""Published check numbers as display rows. The window and the report share them.

Every field is copied from a core result. Nothing is divided, compared or
derived again here.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from jointbution.core import (
    AssessmentApplicability,
    AssessmentCheckKind,
    AssessmentEvaluation,
    EdgeShearOutResult,
    FastenerInteractionResult,
    FastenerTensionResult,
    JointAssessment,
    JointConfiguration,
    NetSectionResult,
    PreloadedBoltResult,
    Quantity,
    RigidPlanarGroupResult,
    ScalarStiffnessGroupResult,
)
from jointbution.orchestration import FrozenResultBundle


@dataclass(frozen=True, slots=True)
class ConnectorForceView:
    """Common connector force row shared by R0 and R1 result payloads."""

    fastener_id: str
    x_mm: float
    y_mm: float
    qx_n: float
    qy_n: float
    magnitude_n: float


def connector_force_views(bundle: FrozenResultBundle) -> tuple[ConnectorForceView, ...]:
    """Adapt R0 or R1 fastener rows to the shared force view."""

    result = bundle.run.result
    if isinstance(result, RigidPlanarGroupResult):
        return tuple(
            ConnectorForceView(
                fastener_id=item.fastener_id,
                x_mm=item.x_mm,
                y_mm=item.y_mm,
                qx_n=item.qx_n,
                qy_n=item.qy_n,
                magnitude_n=item.magnitude_n,
            )
            for item in result.fasteners
        )
    if isinstance(result, ScalarStiffnessGroupResult):
        return tuple(
            ConnectorForceView(
                fastener_id=item.fastener_id,
                x_mm=item.x_mm,
                y_mm=item.y_mm,
                qx_n=item.qx_n,
                qy_n=item.qy_n,
                magnitude_n=item.magnitude_n,
            )
            for item in result.fasteners
        )
    raise TypeError("Unsupported analysis result payload.")


def canonical_magnitude(quantity: Quantity | None, unit: str) -> float | None:
    """Published magnitude in one canonical unit. Missing stays missing."""

    if quantity is None:
        return None
    return quantity.convert_to(unit).value


def _number(value: float) -> str:
    return format(value, ".15g")


@dataclass(frozen=True, slots=True)
class JointCheckRow:
    """One required check row copied from ``assess_joint_bundle``.

    Demand, capacity and the reserve factor are the published core numbers
    in canonical newtons. ``None`` stays missing. This row does not divide
    capacity by demand again, and ``governing`` repeats the core plane id.
    """

    check_id: str
    kind: AssessmentCheckKind
    subject: str
    method_id: str | None
    applicability: AssessmentApplicability
    evaluation: AssessmentEvaluation
    demand_n: float | None
    capacity_n: float | None
    reserve_factor: float | None
    governing: bool
    missing_inputs: tuple[str, ...]
    warnings: tuple[str, ...]
    details: tuple[tuple[str, str], ...]
    required: bool = True
    applicability_basis: str = ""


def _format_optional_magnitude(quantity: Quantity | None, unit: str) -> str | None:
    magnitude = canonical_magnitude(quantity, unit)
    if magnitude is None:
        return None
    return _number(magnitude)


def _format_optional_ratio(value: float | None) -> str | None:
    if value is None:
        return None
    return _number(value)


def _add_detail(details: list[tuple[str, str]], key: str, value: str | None) -> None:
    if value is not None:
        details.append((key, value))


def _joint_details(
    *,
    configuration: JointConfiguration | None,
    method_revision: str | None,
    thread_in_shear_plane: bool | None = None,
    shear_area: Quantity | None = None,
    fsu: Quantity | None = None,
    edge_distance_ratio: float | None = None,
    thickness_diameter_ratio: float | None = None,
    fbru: Quantity | None = None,
) -> tuple[tuple[str, str], ...]:
    """Copy published fields into tooltip pairs. Missing fields are omitted."""

    details: list[tuple[str, str]] = []
    if configuration is not None:
        details.append(("configuration", configuration.value))
    _add_detail(details, "method_revision", method_revision)
    if thread_in_shear_plane is not None:
        details.append(("thread_in_shear_plane", "yes" if thread_in_shear_plane else "no"))
    _add_detail(details, "shear_area_mm2", _format_optional_magnitude(shear_area, "mm**2"))
    _add_detail(details, "fsu_mpa", _format_optional_magnitude(fsu, "MPa"))
    _add_detail(details, "edge_distance_ratio", _format_optional_ratio(edge_distance_ratio))
    _add_detail(
        details,
        "thickness_diameter_ratio",
        _format_optional_ratio(thickness_diameter_ratio),
    )
    _add_detail(details, "fbru_mpa", _format_optional_magnitude(fbru, "MPa"))
    return tuple(details)


def _joint_subject(fastener_id: str, part_id: str | None = None) -> str:
    if part_id is None:
        return fastener_id
    return f"{fastener_id} / {part_id}"


def _shear_out_details(item: EdgeShearOutResult) -> tuple[tuple[str, str], ...]:
    """Copy published shear-out fields. Nothing is derived again here."""

    details: list[tuple[str, str]] = list(
        _joint_details(
            configuration=item.configuration,
            method_revision=item.check.method_revision,
            fsu=item.fsu,
            edge_distance_ratio=item.edge_distance_ratio,
        )
    )
    if item.length_rule is not None:
        details.append(("length_rule", item.length_rule.value))
    _add_detail(
        details,
        "shear_out_length_mm",
        _format_optional_magnitude(item.shear_out_length, "mm"),
    )
    _add_detail(
        details,
        "edge_force_n",
        _format_optional_magnitude(item.edge_force, "N"),
    )
    if item.fsu_estimated:
        details.append(("fsu_estimated", "yes"))
    _add_detail(details, "applicability_basis", item.check.applicability_basis)
    return tuple(details)


def _net_section_details(item: NetSectionResult) -> tuple[tuple[str, str], ...]:
    """Copy published net-section fields. Areas and ``K_R`` are not recomputed."""

    details: list[tuple[str, str]] = list(
        _joint_details(
            configuration=item.configuration,
            method_revision=item.check.method_revision,
        )
    )
    if item.geometry is not None:
        details.append(("geometry", item.geometry.value))
    _add_detail(
        details,
        "gross_area_mm2",
        _format_optional_magnitude(item.gross_area, "mm**2"),
    )
    _add_detail(
        details,
        "hole_area_mm2",
        _format_optional_magnitude(item.hole_area, "mm**2"),
    )
    _add_detail(
        details,
        "net_area_mm2",
        _format_optional_magnitude(item.net_area, "mm**2"),
    )
    _add_detail(details, "hole_fraction", _format_optional_ratio(item.hole_fraction))
    if item.governing_fastener_ids:
        details.append(("governing_fasteners", ", ".join(item.governing_fastener_ids)))
    if item.tension_source is not None:
        details.append(("tension_source", item.tension_source.value))
    if item.reduction_source is not None:
        details.append(("reduction_source", item.reduction_source.value))
    _add_detail(
        details,
        "reduction_factor",
        None if item.reduction_factor is None else _number(item.reduction_factor),
    )
    _add_detail(details, "ftu_mpa", _format_optional_magnitude(item.ftu, "MPa"))
    _add_detail(details, "applicability_basis", item.check.applicability_basis)
    return tuple(details)


def _tension_details(item: FastenerTensionResult) -> tuple[tuple[str, str], ...]:
    details: list[tuple[str, str]] = []
    _add_detail(details, "method_revision", item.check.method_revision)
    _add_detail(
        details, "tension_capacity_n", _format_optional_magnitude(item.tension_capacity, "N")
    )
    _add_detail(details, "preload_max_n", _format_optional_magnitude(item.preload_max, "N"))
    _add_detail(details, "joint_load_fraction", _format_optional_ratio(item.joint_load_fraction))
    _add_detail(
        details, "separation_load_n", _format_optional_magnitude(item.separation_load, "N")
    )
    _add_detail(details, "rupture_load_n", _format_optional_magnitude(item.rupture_load, "N"))
    _add_detail(details, "tension_mode", item.mode)
    _add_detail(details, "heel_axis", item.heel_axis_id)
    return tuple(details)


def _preloaded_details(item: PreloadedBoltResult) -> tuple[tuple[str, str], ...]:
    details: list[tuple[str, str]] = []
    _add_detail(details, "method_revision", item.check.method_revision)
    _add_detail(details, "preload_max_n", _format_optional_magnitude(item.preload_max, "N"))
    _add_detail(details, "preload_min_n", _format_optional_magnitude(item.preload_min, "N"))
    if item.check.kind is AssessmentCheckKind.BOLT_TIGHTENING:
        _add_detail(
            details, "equivalent_stress_mpa", _format_optional_magnitude(item.demand, "MPa")
        )
        _add_detail(details, "tightening_condition", item.mode)
        _add_detail(details, "fty_mpa", _format_optional_magnitude(item.capacity, "MPa"))
    elif item.check.kind is AssessmentCheckKind.UNDER_HEAD_CRUSHING:
        _add_detail(details, "crushing_criterion", item.mode)
    else:
        _add_detail(details, "tension_mode", item.mode)
    _add_detail(
        details,
        "stress_amplitude_mpa",
        _format_optional_magnitude(item.stress_amplitude, "MPa"),
    )
    if item.check.applicability is AssessmentApplicability.OUT_OF_SCOPE:
        _add_detail(details, "applicability_basis", item.check.applicability_basis)
    return tuple(details)


def _interaction_details(item: FastenerInteractionResult) -> tuple[tuple[str, str], ...]:
    details: list[tuple[str, str]] = []
    _add_detail(details, "method_revision", item.check.method_revision)
    for plane in item.planes:
        if plane.shear_plane_id == item.governing_shear_plane_id:
            details.append(
                ("thread_in_shear_plane", "yes" if plane.thread_in_shear_plane else "no")
            )
            _add_detail(details, "shear_ratio", _format_optional_ratio(plane.shear_ratio))
            _add_detail(details, "tension_ratio", _format_optional_ratio(plane.tension_ratio))
    return tuple(details)


def joint_rows(assessed: JointAssessment) -> tuple[JointCheckRow, ...]:
    """Project the selected set in the core report order.

    Shear contributes one row per plane. Bearing and edge shear-out
    contribute one row per fastener and layer. Net section contributes one
    row per layer. Demand for shear-out is the published edge force. Demand for
    net section is the published tension load.
    """

    rows: list[JointCheckRow] = []
    for shear in assessed.fastener_shear:
        governing_plane_id = shear.governing_shear_plane_id
        for plane in shear.planes:
            rows.append(
                JointCheckRow(
                    check_id=shear.check.check_id,
                    kind=shear.check.kind,
                    subject=_joint_subject(shear.fastener_id, plane.shear_plane_id),
                    method_id=shear.check.method_id,
                    applicability=shear.check.applicability,
                    evaluation=shear.check.evaluation,
                    demand_n=canonical_magnitude(plane.plane_load, "N"),
                    capacity_n=canonical_magnitude(plane.allowable_load, "N"),
                    reserve_factor=plane.reserve_factor,
                    governing=plane.shear_plane_id == governing_plane_id,
                    missing_inputs=shear.check.missing_inputs,
                    warnings=shear.check.warnings,
                    details=_joint_details(
                        configuration=shear.configuration,
                        method_revision=shear.check.method_revision,
                        thread_in_shear_plane=plane.thread_in_shear_plane,
                        shear_area=plane.shear_area,
                        fsu=plane.fsu,
                    ),
                )
            )
    for bearing in assessed.member_bearing:
        rows.append(
            JointCheckRow(
                check_id=bearing.check.check_id,
                kind=bearing.check.kind,
                subject=_joint_subject(bearing.fastener_id, bearing.layer_id),
                method_id=bearing.check.method_id,
                applicability=bearing.check.applicability,
                evaluation=bearing.check.evaluation,
                demand_n=canonical_magnitude(bearing.bearing_load, "N"),
                capacity_n=canonical_magnitude(bearing.allowable_load, "N"),
                reserve_factor=bearing.reserve_factor,
                governing=False,
                missing_inputs=bearing.check.missing_inputs,
                warnings=bearing.check.warnings,
                details=_joint_details(
                    configuration=bearing.configuration,
                    method_revision=bearing.check.method_revision,
                    edge_distance_ratio=bearing.edge_distance_ratio,
                    thickness_diameter_ratio=bearing.thickness_diameter_ratio,
                    fbru=bearing.fbru,
                ),
            )
        )
    for shear_out in assessed.edge_shear_out:
        rows.append(
            JointCheckRow(
                check_id=shear_out.check.check_id,
                kind=shear_out.check.kind,
                subject=_joint_subject(shear_out.fastener_id, shear_out.layer_id),
                method_id=shear_out.check.method_id,
                applicability=shear_out.check.applicability,
                evaluation=shear_out.check.evaluation,
                demand_n=canonical_magnitude(shear_out.edge_force, "N"),
                capacity_n=canonical_magnitude(shear_out.allowable_load, "N"),
                reserve_factor=shear_out.reserve_factor,
                governing=False,
                missing_inputs=shear_out.check.missing_inputs,
                warnings=shear_out.check.warnings,
                details=_shear_out_details(shear_out),
            )
        )
    for section in assessed.net_section:
        rows.append(
            JointCheckRow(
                check_id=section.check.check_id,
                kind=section.check.kind,
                subject=section.layer_id,
                method_id=section.check.method_id,
                applicability=section.check.applicability,
                evaluation=section.check.evaluation,
                demand_n=canonical_magnitude(section.tension_load, "N"),
                capacity_n=canonical_magnitude(section.allowable_load, "N"),
                reserve_factor=section.reserve_factor,
                governing=False,
                missing_inputs=section.check.missing_inputs,
                warnings=section.check.warnings,
                details=_net_section_details(section),
            )
        )
    for tension in assessed.fastener_tension:
        rows.append(
            JointCheckRow(
                check_id=tension.check.check_id,
                kind=tension.check.kind,
                subject=_joint_subject(tension.fastener_id),
                method_id=tension.check.method_id,
                applicability=tension.check.applicability,
                evaluation=tension.check.evaluation,
                demand_n=canonical_magnitude(tension.tension, "N"),
                capacity_n=canonical_magnitude(tension.allowable_load, "N"),
                reserve_factor=tension.reserve_factor,
                governing=False,
                missing_inputs=tension.check.missing_inputs,
                warnings=tension.check.warnings,
                details=_tension_details(tension),
            )
        )
    for interaction in assessed.fastener_interaction:
        rows.append(
            JointCheckRow(
                check_id=interaction.check.check_id,
                kind=interaction.check.kind,
                subject=_joint_subject(
                    interaction.fastener_id, interaction.governing_shear_plane_id
                ),
                method_id=interaction.check.method_id,
                applicability=interaction.check.applicability,
                evaluation=interaction.check.evaluation,
                # Two different loads interact, so no single demand is shown.
                demand_n=None,
                capacity_n=None,
                reserve_factor=interaction.reserve_factor,
                governing=False,
                missing_inputs=interaction.check.missing_inputs,
                warnings=interaction.check.warnings,
                details=_interaction_details(interaction),
            )
        )
    for bolt in assessed.preloaded_bolts:
        # Tightening compares stresses; they are listed in the details.
        in_newtons = bolt.check.kind is not AssessmentCheckKind.BOLT_TIGHTENING
        rows.append(
            JointCheckRow(
                check_id=bolt.check.check_id,
                kind=bolt.check.kind,
                subject=_joint_subject(bolt.fastener_id, bolt.location),
                method_id=bolt.check.method_id,
                applicability=bolt.check.applicability,
                evaluation=bolt.check.evaluation,
                demand_n=canonical_magnitude(bolt.demand, "N") if in_newtons else None,
                capacity_n=canonical_magnitude(bolt.capacity, "N") if in_newtons else None,
                reserve_factor=bolt.reserve_factor,
                governing=False,
                missing_inputs=(*bolt.check.missing_inputs, *bolt.open_inputs),
                warnings=bolt.check.warnings,
                details=_preloaded_details(bolt),
            )
        )
    checks = {item.check.check_id: item.check for item in assessed.ordered_results()}
    return tuple(
        replace(
            row,
            required=checks[row.check_id].required,
            applicability_basis=checks[row.check_id].applicability_basis,
        )
        if row.check_id in checks
        else row
        for row in rows
    )
