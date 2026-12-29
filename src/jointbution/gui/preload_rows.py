"""Qt-free rows of the preloaded-bolt dialog.

``preload_columns`` reads one column per threaded fastener and
``document_with_preload`` returns an edited copy. A blank cell is ``None``
and stays missing. Nothing here computes a preload.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace

from jointbution.core import (
    BoltPreloadDefinition,
    DomainError,
    FastenerKind,
    FayingSurface,
    PreloadedJointSettings,
    PreloadMethod,
    ProjectDocument,
    Quantity,
    ScatterBasis,
    preload_fields_not_used,
)
from jointbution.gui.presenter import GuiError, keep_or_number, keep_or_user_quantity
from jointbution.reporting.preload_fields import PRELOAD_FIELDS


@dataclass(frozen=True, slots=True)
class PreloadColumn:
    """One fastener. ``method is None`` means it has no preload block."""

    fastener_id: str
    method: PreloadMethod | None
    faying_surface: FayingSurface
    values: Mapping[str, float | None]
    scatter_basis: ScatterBasis | None = None


def unused_fields(method: PreloadMethod | None) -> frozenset[str]:
    """Rows that the chosen method does not read."""

    if method is None:
        return frozenset(name for name, _ in PRELOAD_FIELDS)
    return frozenset(preload_fields_not_used(method))


def preload_columns(document: ProjectDocument) -> tuple[PreloadColumn, ...]:
    assessment = document.assessment_input
    if assessment is None:
        return ()
    columns: list[PreloadColumn] = []
    for item in assessment.fasteners:
        if item.kind is FastenerKind.RIVET:
            continue
        preload = item.preload
        values: dict[str, float | None] = {}
        for name, unit in PRELOAD_FIELDS:
            stored = None if preload is None else getattr(preload, name)
            if isinstance(stored, Quantity) and unit is not None:
                stored = stored.convert_to(unit).value
            values[name] = stored
        columns.append(
            PreloadColumn(
                item.fastener_id,
                None if preload is None else preload.method,
                FayingSurface.OTHER if preload is None else preload.faying_surface,
                values,
                None if preload is None else preload.scatter_basis,
            )
        )
    return tuple(columns)


def _definition(
    column: PreloadColumn, stored: BoltPreloadDefinition | None
) -> BoltPreloadDefinition | None:
    if column.method is None:
        return None
    unused = unused_fields(column.method)
    quantities: dict[str, Quantity | None] = {}
    numbers: dict[str, float | None] = {}
    for name, unit in PRELOAD_FIELDS:
        value = None if name in unused else column.values.get(name)
        if unit is None:
            previous_number = None if stored is None else getattr(stored, name)
            numbers[name] = keep_or_number(previous_number, value)
        elif value is None:
            quantities[name] = None
        else:
            previous = None if stored is None else getattr(stored, name)
            quantities[name] = keep_or_user_quantity(previous, value, unit)
    return BoltPreloadDefinition(
        method=column.method,
        faying_surface=column.faying_surface,
        scatter_basis=None if "scatter_basis" in unused else column.scatter_basis,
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


def document_with_preload(
    document: ProjectDocument,
    columns: Sequence[PreloadColumn],
    factors: Mapping[str, float | None],
    requirements: Mapping[str, bool],
) -> ProjectDocument:
    """Store the preload of every column and the project factors as one edit."""

    assessment = document.assessment_input
    if assessment is None:
        return document
    by_id = {column.fastener_id: column for column in columns}
    stored = assessment.preloaded_joint
    factors = {name: keep_or_number(getattr(stored, name), factors[name]) for name in factors}
    try:
        return replace(
            document,
            assessment_input=replace(
                assessment,
                fasteners=tuple(
                    replace(item, preload=_definition(by_id[item.fastener_id], item.preload))
                    if item.fastener_id in by_id
                    else item
                    for item in assessment.fasteners
                ),
                preloaded_joint=PreloadedJointSettings(
                    ultimate_to_limit_ratio=factors["ultimate_to_limit_ratio"],
                    fitting_factor=factors["fitting_factor"],
                    separation_factor=factors["separation_factor"],
                    slip_factor=factors["slip_factor"],
                    yield_factor=factors["yield_factor"],
                    require_separation=requirements["require_separation"],
                    require_slip=requirements["require_slip"],
                    require_yield=requirements["require_yield"],
                    require_crushing=requirements["require_crushing"],
                    require_tightening=requirements["require_tightening"],
                ),
            ),
        )
    except DomainError as exc:
        raise GuiError(exc.code, str(exc)) from exc
