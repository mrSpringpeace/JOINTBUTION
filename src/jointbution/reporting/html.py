"""Assessment report as one self-contained HTML file.

The markup stays within what ``QTextDocument`` prints, so the PDF export of
the window and the browser show the same report.
"""

from __future__ import annotations

from collections.abc import Sequence
from html import escape

from jointbution.core import (
    AllowableBasisMode,
    BoltPreloadDefinition,
    LoadCaseDefinition,
    MetalJointAssessmentInput,
    Quantity,
)
from jointbution.reporting.model import AssessmentReport, ReportLoadSet
from jointbution.reporting.preload_fields import (
    FACTOR_FIELDS,
    PRELOAD_FIELDS,
    REQUIREMENT_FIELDS,
)
from jointbution.reporting.rows import JointCheckRow
from jointbution.reporting.text import (
    Translator,
    check_detail_lines,
    check_status_text,
    number_text,
    reserve_factor_text,
)

_STYLE = """
body { font-family: "Segoe UI", "Noto Sans", sans-serif; font-size: 9pt; color: #181d23; }
h1 { font-size: 16pt; margin: 0 0 4px 0; }
h2 { font-size: 12pt; margin: 18px 0 6px 0; color: #0f4680; }
h3 { font-size: 10pt; margin: 12px 0 4px 0; }
table { border-collapse: collapse; margin: 4px 0 8px 0; }
th { background: #e9ebee; text-align: left; }
th, td { border: 1px solid #bfc4cb; padding: 3px 6px; vertical-align: top; }
td.n { text-align: right; }
.pass { color: #14532f; } .fail { color: #8f1a13; font-weight: bold; }
.incomplete { color: #6e3a00; }
.verdict { font-size: 13pt; font-weight: bold; } .small { color: #48525c; font-size: 8pt; }
"""


class _Cell(str):
    """Markup that is already escaped."""


def _html(value: object) -> str:
    if isinstance(value, _Cell):
        return value
    return "" if value is None else escape(str(value))


def _magnitude(quantity: Quantity | None, unit: str) -> str:
    return "" if quantity is None else format(quantity.convert_to(unit).value, ".7g")


def _table(
    headers: Sequence[str],
    rows: Sequence[Sequence[object]],
    numeric: Sequence[int] = (),
) -> str:
    if not rows:
        return ""
    lines = ['<table border="1" cellspacing="0" cellpadding="3">', "<tr>"]
    lines.extend(f"<th>{escape(text)}</th>" for text in headers)
    lines.append("</tr>")
    for row in rows:
        lines.append("<tr>")
        for column, value in enumerate(row):
            attribute = ' class="n" align="right"' if column in numeric else ""
            lines.append(f"<td{attribute}>{_html(value)}</td>")
        lines.append("</tr>")
    lines.append("</table>")
    return "\n".join(lines)


def _state(css: str, text: str) -> _Cell:
    return _Cell(f'<span class="{css}">{escape(text)}</span>')


def render_html(report: AssessmentReport, tr: Translator, *, language: str) -> str:
    """The whole report in one language."""

    title = tr("report.title")
    project = report.document.project
    parts = [
        "<!DOCTYPE html>",
        f'<html lang="{escape(language)}"><head><meta charset="utf-8">',
        f"<title>{escape(title)} — {escape(project.name)}</title>",
        f"<style>{_STYLE}</style></head><body>",
        f"<h1>{escape(title)}: {escape(project.name)}</h1>",
        *_verdict(report, tr),
        *_identity(report, tr),
        *_envelope(report, tr),
        *_inputs(report, tr),
    ]
    for load_set in report.load_sets:
        parts.extend(_load_set(report, load_set, tr))
    parts.extend(_sources(report, tr))
    parts.append("</body></html>")
    return "\n".join(part for part in parts if part) + "\n"


def _verdict(report: AssessmentReport, tr: Translator) -> list[str]:
    view = report.envelope
    lines = [f'<p class="verdict">{_state(view.state, tr(f"gui.verdict.{view.state}"))}</p>']
    if view.minimum is not None:
        lines.append(
            "<p>"
            + escape(
                tr(
                    "gui.label.minimum",
                    value=reserve_factor_text(view.minimum.reserve_factor),
                    check=tr(f"gui.joint.kind.{view.minimum.kind.value}"),
                    subject=view.minimum.subject,
                    load_set=view.minimum.governing_load_set_id or "",
                )
            )
            + "</p>"
        )
    notices = [
        tr("gui.notice.load_set_failed", id=load_set.load_set_id, code=load_set.error_code)
        for load_set in report.load_sets
        if load_set.error_code is not None
    ]
    if report.document.assessment_input is None:
        notices.append(tr("report.no_topology"))
    elif view.rows and not view.tension_assessed:
        notices.append(tr("gui.notice.tension_not_assessed"))
    assessment = report.document.assessment_input
    preloaded = assessment is not None and any(
        item.preload is not None for item in assessment.fasteners
    )
    notices.append(
        tr("report.loads_with_limit_checks" if preloaded else "report.loads_are_ultimate")
    )
    lines.extend(f"<p>{escape(text)}</p>" for text in notices)
    return lines


def _identity(report: AssessmentReport, tr: Translator) -> list[str]:
    document = report.document
    settings = document.assessment_settings
    basis = settings.required_statistical_basis
    if settings.allowable_basis_mode is AllowableBasisMode.STATISTICAL_BASIS and basis:
        mode = tr(
            "gui.allowables.mode.statistical_basis",
            basis=tr(f"gui.allowables.basis.{basis.value}"),
        )
    else:
        mode = tr("gui.allowables.mode.single_value")
    method = document.analysis_settings
    rows: list[tuple[object, object]] = [
        (tr("gui.label.project_id"), document.project.project_id),
        (tr("report.revision"), document.input_revision),
        (tr("report.application"), f"JOINTBUTION {report.application_version}"),
        (tr("report.assessment_hash"), report.identity.assessment_hash),
        (tr("gui.label.analysis_method"), f"{method.method_id} {method.method_revision}"),
        (tr("report.check_set"), tr(f"gui.joint.check_set.{settings.check_set.value}")),
        (tr("report.allowable_mode"), mode),
        (
            tr("report.length_rule"),
            tr(f"gui.enum.shear_out_length_rule.{settings.shear_out_length_rule.value}"),
        ),
    ]
    rows.extend(
        (
            tr("report.library"),
            f"{item.library_id} {item.library_revision}, SHA-256 {item.content_sha256}",
        )
        for item in report.identity.snapshots
    )
    return [
        f"<h2>{escape(tr('report.section.identity'))}</h2>",
        _table((tr("report.column.item"), tr("report.column.value")), rows),
    ]


def _envelope(report: AssessmentReport, tr: Translator) -> list[str]:
    rows = []
    for row in report.envelope.rows:
        status = tr(f"gui.envelope.state.{row.state}")
        if row.load_set_ids:
            status = f"{status}: {', '.join(row.load_set_ids)}"
        rows.append(
            (
                tr(f"gui.joint.kind.{row.kind.value}"),
                row.subject,
                reserve_factor_text(row.reserve_factor),
                row.governing_load_set_id,
                _state(row.state, status),
            )
        )
    if not rows:
        return []
    keys = ("check", "subject", "reserve_factor", "governing_load_set", "status")
    return [
        f"<h2>{escape(tr('report.section.envelope'))}</h2>",
        _table([tr(f"gui.joint.column.{key}") for key in keys], rows, numeric=(2,)),
    ]


def _inputs(report: AssessmentReport, tr: Translator) -> list[str]:
    fasteners = report.document.analysis_input.fasteners
    lines = [
        f"<h2>{escape(tr('report.section.inputs'))}</h2>",
        _table(
            [tr(f"gui.column.{key}") for key in ("id", "x_mm", "y_mm", "weight", "stiffness")],
            [
                (
                    item.fastener_id,
                    _magnitude(item.x, "mm"),
                    _magnitude(item.y, "mm"),
                    _magnitude(item.relative_weight, "dimensionless"),
                    _magnitude(item.scalar_stiffness, "N/mm"),
                )
                for item in fasteners
            ],
            numeric=(1, 2, 3, 4),
        ),
    ]
    assessment = report.document.assessment_input
    if assessment is not None:
        lines.extend(_topology(assessment, tr))
    return lines


def _topology(assessment: MetalJointAssessmentInput, tr: Translator) -> list[str]:
    members = {item.member_id: item for item in assessment.members}
    column = "report.column."
    lines = [
        f"<h3>{escape(tr('report.section.stack'))}</h3>",
        _table(
            [tr(column + key) for key in ("layer", "member", "material", "thickness")],
            [
                (
                    layer.layer_id,
                    layer.member_id,
                    " ".join(
                        (
                            members[layer.member_id].material_designation,
                            members[layer.member_id].condition,
                            members[layer.member_id].product_form,
                            members[layer.member_id].direction,
                        )
                    ),
                    _magnitude(layer.thickness, "mm"),
                )
                for layer in assessment.stack_layers
            ],
            numeric=(3,),
        ),
        f"<h3>{escape(tr('gui.page.fasteners'))}</h3>",
        _table(
            [
                tr("gui.column.id"),
                tr(column + "kind"),
                tr(column + "material"),
                tr(column + "diameter"),
                tr("gui.column.hole_mm"),
                tr(column + "minor_area"),
                tr("gui.column.tensile_area"),
                tr("gui.column.preload_max"),
                tr("gui.column.load_fraction"),
            ],
            [
                (
                    item.fastener_id,
                    tr(f"gui.enum.fastener_kind.{item.kind.value}"),
                    f"{item.material_designation} {item.condition}",
                    _magnitude(item.diameter, "mm"),
                    _magnitude(item.hole_diameter, "mm"),
                    _magnitude(item.thread_minor_area, "mm**2"),
                    _magnitude(item.thread_tensile_area, "mm**2"),
                    _magnitude(item.preload_max, "N"),
                    "" if item.joint_load_fraction is None else f"{item.joint_load_fraction:g}",
                )
                for item in assessment.fasteners
            ],
            numeric=(3, 4, 5, 6, 7, 8),
        ),
    ]
    edges = [
        (
            item.fastener_id,
            edge.layer_id,
            _magnitude(edge.edge_distance, "mm"),
            _magnitude(edge.edge_normal_angle, "deg"),
        )
        for item in assessment.fasteners
        for edge in item.edge_distances
    ]
    if edges:
        lines.append(f"<h3>{escape(tr('report.section.edges'))}</h3>")
        lines.append(
            _table(
                [tr("gui.column.id")]
                + [tr(column + key) for key in ("layer", "edge_distance", "edge_normal")],
                edges,
                numeric=(2, 3),
            )
        )
    lines.extend(_preload_inputs(assessment, tr))
    if assessment.net_sections:
        keys = ("layer", "geometry", "gross_width", "holes", "net_area", "tension", "reduction")
        lines.append(f"<h3>{escape(tr('gui.joint.kind.net_section_tension'))}</h3>")
        lines.append(
            _table(
                [tr(column + key) for key in keys],
                [
                    (
                        item.layer_id,
                        tr(f"gui.enum.net_section_geometry.{item.geometry.value}"),
                        _magnitude(item.gross_width, "mm"),
                        item.holes_in_row,
                        _magnitude(item.net_area, "mm**2"),
                        _magnitude(item.tension_load, "N")
                        or tr(f"gui.enum.net_section_tension_source.{item.tension_source.value}"),
                        tr(f"gui.enum.net_section_reduction_source.{item.reduction_source.value}")
                        if item.reduction_factor is None
                        else f"{item.reduction_factor:g}",
                    )
                    for item in assessment.net_sections
                ],
                numeric=(2, 3, 4),
            )
        )
    if assessment.heel_axes:
        lines.append(f"<h3>{escape(tr('gui.tab.heel_axes'))}</h3>")
        lines.append(
            _table(
                [tr(f"gui.column.{key}") for key in ("id", "x_mm", "y_mm", "direction_deg")],
                [
                    (
                        item.axis_id,
                        _magnitude(item.x, "mm"),
                        _magnitude(item.y, "mm"),
                        _magnitude(item.direction_angle, "deg"),
                    )
                    for item in assessment.heel_axes
                ],
                numeric=(1, 2, 3),
            )
        )
    return lines


def _preload_text(preload: BoltPreloadDefinition, name: str, unit: str | None) -> str:
    value = getattr(preload, name)
    if value is None:
        return ""
    return f"{value:g}" if unit is None else _magnitude(value, unit)


def _preload_inputs(assessment: MetalJointAssessmentInput, tr: Translator) -> list[str]:
    """Stated preload inputs, one column per bolt, and the factors of the joint."""

    stated = [
        (item.fastener_id, item.preload)
        for item in assessment.fasteners
        if item.preload is not None
    ]
    if not stated:
        return []
    joint = assessment.preloaded_joint
    rows: list[tuple[object, ...]] = [
        (
            tr("gui.preload.field.method"),
            *(tr(f"gui.enum.preload_method.{item.method.value}") for _, item in stated),
        )
    ]
    for name, unit in PRELOAD_FIELDS:
        texts = [_preload_text(item, name, unit) for _, item in stated]
        if any(texts):
            rows.append((tr(f"gui.preload.field.{name}"), *texts))
    bases = [
        "" if item.scatter_basis is None
        else tr(f"gui.enum.scatter_basis.{item.scatter_basis.value}")
        for _, item in stated
    ]
    if any(bases):
        rows.append((tr("gui.preload.field.scatter_basis"), *bases))
    rows.append(
        (
            tr("gui.preload.field.faying_surface"),
            *(tr(f"gui.enum.faying_surface.{item.faying_surface.value}") for _, item in stated),
        )
    )
    factors: list[tuple[object, ...]] = []
    for name in FACTOR_FIELDS:
        value = getattr(joint, name)
        factors.append((tr(f"gui.preload.factor.{name}"), "" if value is None else f"{value:g}"))
    for name in REQUIREMENT_FIELDS:
        answer = tr("report.yes") if getattr(joint, name) else tr("report.no")
        factors.append((tr(f"gui.preload.require.{name}"), answer))
    return [
        f"<h3>{escape(tr('report.section.preload'))}</h3>",
        f"<p>{escape(tr('report.preload_scope'))}</p>",
        _table((tr("report.column.item"), tr("report.column.value")), factors),
        _table(
            (tr("gui.column.preload_input"), *(name for name, _ in stated)),
            rows,
            numeric=tuple(range(1, len(stated) + 1)),
        ),
    ]


def _loads(definition: LoadCaseDefinition, tr: Translator) -> list[str]:
    lines = [
        _table(
            [tr(f"gui.column.{key}") for key in ("id", "fx_n", "fy_n", "x_mm", "y_mm")],
            [
                (
                    item.load_id,
                    _magnitude(item.fx, "N"),
                    _magnitude(item.fy, "N"),
                    _magnitude(item.x, "mm"),
                    _magnitude(item.y, "mm"),
                )
                for item in definition.forces
            ],
            numeric=(1, 2, 3, 4),
        ),
        _table(
            [tr("gui.column.id"), tr("gui.column.mz")],
            [(item.load_id, _magnitude(item.mz, "N*mm")) for item in definition.free_moments],
            numeric=(1,),
        ),
        _table(
            [tr("gui.column.id"), tr("report.column.tension")],
            [
                (item.fastener_id, _magnitude(item.tension, "N"))
                for item in definition.fastener_tensions
            ],
            numeric=(1,),
        ),
        _table(
            [tr("gui.column.id"), tr("report.column.section_tension")],
            [
                (item.layer_id, _magnitude(item.tension, "N"))
                for item in definition.net_section_tensions
            ],
            numeric=(1,),
        ),
    ]
    load = definition.out_of_plane
    if load is not None:
        lines.append(
            _table(
                [tr(f"gui.column.{key}") for key in ("fz_n", "mx_nmm", "my_nmm")],
                [
                    (
                        _magnitude(load.fz, "N"),
                        _magnitude(load.mx, "N*mm"),
                        _magnitude(load.my, "N*mm"),
                    )
                ],
                numeric=(0, 1, 2),
            )
        )
    return lines


def _check_row(row: JointCheckRow, tr: Translator) -> tuple[object, ...]:
    detail = "<br>".join(escape(line) for line in check_detail_lines(tr, row))
    state = {"pass": "pass", "fail": "fail"}.get(row.evaluation.value, "incomplete")
    return (
        tr(f"gui.joint.kind.{row.kind.value}"),
        row.subject,
        number_text(row.demand_n),
        number_text(row.capacity_n),
        reserve_factor_text(row.reserve_factor),
        _state(state, check_status_text(tr, row)),
        _Cell(f'<span class="small">{detail}</span>'),
    )


def _load_set(report: AssessmentReport, load_set: ReportLoadSet, tr: Translator) -> list[str]:
    definition = load_set.definition
    name = f"{load_set.load_set_id} — {definition.title}" if definition.title else (
        load_set.load_set_id
    )
    lines = [f"<h2>{escape(tr('report.section.load_set', id=name))}</h2>"]
    if isinstance(definition, LoadCaseDefinition):
        lines.extend(_loads(definition, tr))
    else:
        terms = " + ".join(f"{term.factor:g}·{term.case_id}" for term in definition.terms)
        lines.append(f"<p>{escape(tr('report.combination', terms=terms))}</p>")
    if report.document.assessment_input is not None:
        value = _magnitude(load_set.temperature.value, "degC") or "—"
        origin = tr(f"report.temperature_origin.{load_set.temperature.origin}")
        lines.append(f"<p>{escape(tr('report.temperature', value=value, origin=origin))}</p>")
    if load_set.error_code is not None:
        text = tr("gui.notice.load_set_failed", id=load_set.load_set_id, code=load_set.error_code)
        lines.append(f"<p>{_state('fail', text)}</p>")
    if load_set.forces:
        lines.append(f"<h3>{escape(tr('report.section.forces'))}</h3>")
        lines.append(
            _table(
                [tr(f"gui.column.{key}") for key in ("id", "qx_n", "qy_n", "q_mag")],
                [
                    (
                        item.fastener_id,
                        number_text(item.qx_n),
                        number_text(item.qy_n),
                        number_text(item.magnitude_n),
                    )
                    for item in load_set.forces
                ],
                numeric=(1, 2, 3),
            )
        )
        lines.append(
            f'<p class="small">{escape(tr("gui.summary.hash", input_hash=load_set.input_hash))}</p>'
        )
    if load_set.rows:
        keys = ("check", "subject", "demand", "capacity", "reserve_factor", "status")
        lines.append(f"<h3>{escape(tr('report.section.checks'))}</h3>")
        lines.append(
            _table(
                [tr(f"gui.joint.column.{key}") for key in keys] + [tr("report.column.detail")],
                [_check_row(row, tr) for row in load_set.rows],
                numeric=(2, 3, 4),
            )
        )
    return lines


def _sources(report: AssessmentReport, tr: Translator) -> list[str]:
    if not report.sources:
        return []
    rows = [
        (
            source.title,
            source.revision,
            source.locator,
            _Cell(
                "<br>".join(escape(text) for text in (source.scope, *source.limitations))
            ),
        )
        for source in report.sources
    ]
    keys = ("source", "revision", "locator", "scope")
    return [
        f"<h2>{escape(tr('report.section.sources'))}</h2>",
        _table([tr(f"report.column.{key}") for key in keys], rows),
    ]
