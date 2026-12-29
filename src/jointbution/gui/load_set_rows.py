"""Qt-free rows of the load-set and tension dialogs.

Each ``..._rows`` function reads rows from a document and each
``document_with_...`` function returns an edited copy. Nothing here computes
a load or a strength. A blank cell is ``None`` and stays missing.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace

from jointbution.core import (
    DomainError,
    FastenerTensionDefinition,
    HeelAxisDefinition,
    LoadCaseDefinition,
    LoadCombinationDefinition,
    LoadCombinationTerm,
    NetSectionTensionDefinition,
    NetSectionTensionSource,
    OutOfPlaneLoadDefinition,
    ProjectDocument,
    Quantity,
)
from jointbution.gui.presenter import (
    BLANK_ID,
    DUPLICATE_ID,
    GuiError,
    keep_or_number,
    keep_or_user_quantity,
)
from jointbution.orchestration import with_load_case

INCOMPLETE_OUT_OF_PLANE = "INCOMPLETE_OUT_OF_PLANE"
EMPTY_COMBINATION = "EMPTY_COMBINATION"
NO_LOAD_CASE = "NO_LOAD_CASE"


@dataclass(frozen=True, slots=True)
class LoadCaseRow:
    """``original_id`` follows a renamed case back to its loads. None is new."""

    original_id: str | None
    case_id: str
    title: str
    temperature_c: float | None


@dataclass(frozen=True, slots=True)
class CombinationRow:
    """``factors`` run in the order of the case rows. None leaves a case out."""

    original_id: str | None
    combination_id: str
    title: str
    temperature_c: float | None
    factors: tuple[float | None, ...]


@dataclass(frozen=True, slots=True)
class AxialLoadRow:
    """Axial load of one case. ``tensions_n`` runs in fastener order.

    ``section_tensions_n`` runs in the order of ``authored_section_layers``.
    """

    case_id: str
    fz_n: float | None
    mx_nmm: float | None
    my_nmm: float | None
    tensions_n: tuple[float | None, ...]
    section_tensions_n: tuple[float | None, ...] = ()


@dataclass(frozen=True, slots=True)
class FastenerInputRow:
    fastener_id: str
    hole_diameter_mm: float | None
    tensile_area_mm2: float | None
    preload_max_n: float | None
    joint_load_fraction: float | None


@dataclass(frozen=True, slots=True)
class HeelAxisRow:
    axis_id: str
    x_mm: float
    y_mm: float
    direction_deg: float


def _shown(quantity: Quantity | None, unit: str) -> float | None:
    return None if quantity is None else quantity.convert_to(unit).value


def _stored(existing: Quantity | None, value: float | None, unit: str) -> Quantity | None:
    return None if value is None else keep_or_user_quantity(existing, value, unit)


def _checked_ids(values: Sequence[str]) -> None:
    if any(value == "" or value != value.strip() for value in values):
        raise GuiError(BLANK_ID, "Identifiers must be non-blank without outer spaces.")
    if len(values) != len(set(values)):
        raise GuiError(DUPLICATE_ID, "Identifiers must be unique.")


def next_short_id(prefix: str, used: Sequence[str]) -> str:
    """First free ID in the ``LC1``, ``LC2`` form of the default case."""

    number = 1
    while f"{prefix}{number}" in used:
        number += 1
    return f"{prefix}{number}"


def load_case_rows(document: ProjectDocument) -> tuple[LoadCaseRow, ...]:
    return tuple(
        LoadCaseRow(
            case.case_id, case.case_id, case.title, _shown(case.design_temperature, "degC")
        )
        for case in with_load_case(document).load_cases
    )


def combination_rows(document: ProjectDocument) -> tuple[CombinationRow, ...]:
    rows: list[CombinationRow] = []
    for item in document.load_combinations:
        factors = {term.case_id: term.factor for term in item.terms}
        rows.append(
            CombinationRow(
                item.combination_id,
                item.combination_id,
                item.title,
                _shown(item.design_temperature, "degC"),
                tuple(factors.get(case.case_id) for case in document.load_cases),
            )
        )
    return tuple(rows)


def document_with_load_sets(
    document: ProjectDocument,
    cases: Sequence[LoadCaseRow],
    combinations: Sequence[CombinationRow],
) -> ProjectDocument:
    """Replace the case and combination list. A kept case keeps its loads."""

    if not cases:
        raise GuiError(NO_LOAD_CASE, "A project needs at least one load case.")
    _checked_ids([row.case_id for row in cases] + [row.combination_id for row in combinations])
    base = with_load_case(document)
    old_cases = {case.case_id: case for case in base.load_cases}
    old_combinations = {item.combination_id: item for item in base.load_combinations}
    try:
        built_cases: list[LoadCaseDefinition] = []
        for row in cases:
            old = None if row.original_id is None else old_cases.get(row.original_id)
            source = LoadCaseDefinition(row.case_id, "") if old is None else old
            built_cases.append(
                replace(
                    source,
                    case_id=row.case_id,
                    title=row.title,
                    design_temperature=_stored(
                        source.design_temperature, row.temperature_c, "degC"
                    ),
                )
            )
        built_combinations: list[LoadCombinationDefinition] = []
        for item in combinations:
            stored = (
                None if item.original_id is None else old_combinations.get(item.original_id)
            )
            old_factors = (
                {} if stored is None else {term.case_id: term.factor for term in stored.terms}
            )
            kept = (
                (case.case_id, keep_or_number(old_factors.get(case.original_id or ""), factor))
                for case, factor in zip(cases, item.factors, strict=True)
            )
            terms = tuple(
                LoadCombinationTerm(case_id, factor)
                for case_id, factor in kept
                if factor is not None
            )
            if not terms:
                raise GuiError(EMPTY_COMBINATION, "A combination needs at least one factor.")
            built_combinations.append(
                LoadCombinationDefinition(
                    item.combination_id,
                    item.title,
                    terms,
                    _stored(
                        None if stored is None else stored.design_temperature,
                        item.temperature_c,
                        "degC",
                    ),
                )
            )
        return replace(
            base,
            load_cases=tuple(built_cases),
            load_combinations=tuple(built_combinations),
        )
    except DomainError as exc:
        raise GuiError(exc.code, str(exc)) from exc


def authored_section_layers(document: ProjectDocument) -> tuple[str, ...]:
    """Layers whose net-section tension is authored, not summed from fasteners."""

    assessment = document.assessment_input
    if assessment is None:
        return ()
    return tuple(
        item.layer_id
        for item in assessment.net_sections
        if item.tension_source is NetSectionTensionSource.AUTHORED
    )


def axial_load_rows(document: ProjectDocument) -> tuple[AxialLoadRow, ...]:
    fastener_ids = [item.fastener_id for item in document.analysis_input.fasteners]
    layer_ids = authored_section_layers(document)
    rows: list[AxialLoadRow] = []
    for case in with_load_case(document).load_cases:
        load = case.out_of_plane
        tensions = {item.fastener_id: item.tension for item in case.fastener_tensions}
        sections = {item.layer_id: item.tension for item in case.net_section_tensions}
        rows.append(
            AxialLoadRow(
                case.case_id,
                None if load is None else _shown(load.fz, "N"),
                None if load is None else _shown(load.mx, "N*mm"),
                None if load is None else _shown(load.my, "N*mm"),
                tuple(_shown(tensions.get(item), "N") for item in fastener_ids),
                tuple(_shown(sections.get(item), "N") for item in layer_ids),
            )
        )
    return tuple(rows)


def fastener_input_rows(document: ProjectDocument) -> tuple[FastenerInputRow, ...]:
    assessment = document.assessment_input
    if assessment is None:
        return ()
    return tuple(
        FastenerInputRow(
            item.fastener_id,
            _shown(item.hole_diameter, "mm"),
            _shown(item.thread_tensile_area, "mm**2"),
            _shown(item.preload_max, "N"),
            item.joint_load_fraction,
        )
        for item in assessment.fasteners
    )


def heel_axis_rows(document: ProjectDocument) -> tuple[HeelAxisRow, ...]:
    assessment = document.assessment_input
    if assessment is None:
        return ()
    return tuple(
        HeelAxisRow(
            item.axis_id,
            item.x.convert_to("mm").value,
            item.y.convert_to("mm").value,
            item.direction_angle.convert_to("deg").value,
        )
        for item in assessment.heel_axes
    )


def _in_stored_order[Item](stored: tuple[Item, ...], edited: tuple[Item, ...]) -> tuple[Item, ...]:
    """Equal content keeps the stored order, so closing a dialog edits nothing."""

    same = len(stored) == len(edited) and all(item in stored for item in edited)
    return stored if same else edited


def _case_with_section_tensions(
    case: LoadCaseDefinition,
    row: AxialLoadRow,
    layer_ids: Sequence[str],
) -> LoadCaseDefinition:
    previous = {item.layer_id: item.tension for item in case.net_section_tensions}
    stated = tuple(
        NetSectionTensionDefinition(
            layer_id, keep_or_user_quantity(previous.get(layer_id), value, "N")
        )
        for layer_id, value in zip(layer_ids, row.section_tensions_n, strict=True)
        if value is not None
    )
    return replace(case, net_section_tensions=_in_stored_order(case.net_section_tensions, stated))


def _case_with_axial_load(
    case: LoadCaseDefinition,
    row: AxialLoadRow,
    fastener_ids: Sequence[str],
) -> LoadCaseDefinition:
    previous = {item.fastener_id: item.tension for item in case.fastener_tensions}
    tensions = tuple(
        FastenerTensionDefinition(
            fastener_id, keep_or_user_quantity(previous.get(fastener_id), value, "N")
        )
        for fastener_id, value in zip(fastener_ids, row.tensions_n, strict=True)
        if value is not None
    )
    tensions = _in_stored_order(case.fastener_tensions, tensions)
    if row.fz_n is None and row.mx_nmm is None and row.my_nmm is None:
        return replace(case, fastener_tensions=tensions, out_of_plane=None)
    if row.fz_n is None or row.mx_nmm is None or row.my_nmm is None:
        raise GuiError(
            INCOMPLETE_OUT_OF_PLANE,
            "Fz, Mx and My are stated together. A zero is written as 0.",
        )
    old = case.out_of_plane
    return replace(
        case,
        fastener_tensions=tensions,
        out_of_plane=OutOfPlaneLoadDefinition(
            keep_or_user_quantity(None if old is None else old.fz, row.fz_n, "N"),
            keep_or_user_quantity(None if old is None else old.mx, row.mx_nmm, "N*mm"),
            keep_or_user_quantity(None if old is None else old.my, row.my_nmm, "N*mm"),
        ),
    )


def document_with_tension_inputs(
    document: ProjectDocument,
    axial: Sequence[AxialLoadRow],
    fasteners: Sequence[FastenerInputRow],
    axes: Sequence[HeelAxisRow],
) -> ProjectDocument:
    """Store axial loads, holes, preload and heel lines as one edit."""

    base = with_load_case(document)
    ids = [item.fastener_id for item in base.analysis_input.fasteners]
    layer_ids = authored_section_layers(base)
    by_case = {row.case_id: row for row in axial}
    by_fastener = {row.fastener_id: row for row in fasteners}
    _checked_ids([row.axis_id for row in axes])
    try:
        cases = tuple(
            _case_with_section_tensions(
                _case_with_axial_load(case, by_case[case.case_id], ids),
                by_case[case.case_id],
                layer_ids,
            )
            for case in base.load_cases
        )
        assessment = base.assessment_input
        if assessment is not None:
            old_axes = {item.axis_id: item for item in assessment.heel_axes}
            built_axes: list[HeelAxisDefinition] = []
            for row in axes:
                old = old_axes.get(row.axis_id)
                built_axes.append(
                    HeelAxisDefinition(
                        row.axis_id,
                        keep_or_user_quantity(None if old is None else old.x, row.x_mm, "mm"),
                        keep_or_user_quantity(None if old is None else old.y, row.y_mm, "mm"),
                        keep_or_user_quantity(
                            None if old is None else old.direction_angle, row.direction_deg, "deg"
                        ),
                    )
                )
            # A tension stated by a case replaces the one stored with the section.
            stated = {item.layer_id for case in cases for item in case.net_section_tensions}
            assessment = replace(
                assessment,
                net_sections=tuple(
                    replace(item, tension_load=None) if item.layer_id in stated else item
                    for item in assessment.net_sections
                ),
                fasteners=tuple(
                    replace(
                        item,
                        hole_diameter=_stored(
                            item.hole_diameter,
                            by_fastener[item.fastener_id].hole_diameter_mm,
                            "mm",
                        ),
                        thread_tensile_area=_stored(
                            item.thread_tensile_area,
                            by_fastener[item.fastener_id].tensile_area_mm2,
                            "mm**2",
                        ),
                        preload_max=_stored(
                            item.preload_max, by_fastener[item.fastener_id].preload_max_n, "N"
                        ),
                        joint_load_fraction=keep_or_number(
                            item.joint_load_fraction,
                            by_fastener[item.fastener_id].joint_load_fraction,
                        ),
                    )
                    for item in assessment.fasteners
                ),
                heel_axes=tuple(built_axes),
            )
        edited = replace(base, load_cases=cases, assessment_input=assessment)
    except DomainError as exc:
        raise GuiError(exc.code, str(exc)) from exc
    # A document without cases stays one when nothing was entered.
    return document if edited == base else edited
