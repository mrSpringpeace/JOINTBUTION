"""Localized words for check rows. The window and the report say the same.

``tr`` is a translator bound to one locale. A code without a catalog text is
shown as the raw code, never hidden.
"""

from __future__ import annotations

from collections.abc import Callable

from jointbution.core import (
    AssessmentApplicability,
    AssessmentCheckKind,
    AssessmentEvaluation,
)
from jointbution.i18n import MissingMessageKeyError
from jointbution.reporting.rows import JointCheckRow

Translator = Callable[..., str]

_FSU_MISSING_PREFIX = "fsu_allowable:"
# Authored IDs. An ID such as "1.50" is not a number.
_TEXT_DETAILS = frozenset({"governing_fasteners", "heel_axis"})
# Tension does not depend on a single- or double-shear configuration.
_AXIAL_KINDS = frozenset(
    {
        AssessmentCheckKind.FASTENER_TENSION,
        AssessmentCheckKind.FASTENER_INTERACTION,
        AssessmentCheckKind.JOINT_SEPARATION,
        AssessmentCheckKind.JOINT_SLIP,
        AssessmentCheckKind.BOLT_YIELD,
        AssessmentCheckKind.UNDER_HEAD_CRUSHING,
        AssessmentCheckKind.BOLT_TIGHTENING,
    }
)


def number_text(value: float | None) -> str:
    """Force to 0.1 N. Stored results and the CLI report keep full precision."""

    return "" if value is None else format(value, ".1f")


def reserve_factor_text(value: float | None) -> str:
    """Three decimals. A failing factor is never rounded up to 1.000."""

    if value is None:
        return ""
    text = format(value, ".3f")
    return "0.999" if value < 1.0 and text == "1.000" else text


def _six_digits(value: str) -> str:
    """Shorten a published number for reading. The row keeps every digit."""

    return format(float(value), ".6g")


def check_status_text(tr: Translator, row: JointCheckRow) -> str:
    # Pass and fail are only legal when the check is applicable. Every
    # other applicability is the status, because not_evaluated alone would
    # hide out of scope, undetermined and not applicable.
    if row.evaluation is not AssessmentEvaluation.NOT_EVALUATED:
        return tr(f"gui.shear.evaluation.{row.evaluation.value}")
    if row.applicability is AssessmentApplicability.APPLICABLE:
        return tr(f"gui.shear.evaluation.{row.evaluation.value}")
    return tr(f"gui.shear.applicability.{row.applicability.value}")


def _localized_or_raw(tr: Translator, key: str, raw: str) -> str:
    try:
        return tr(key)
    except MissingMessageKeyError:
        return raw


def _basis_label(tr: Translator, raw: str) -> str:
    named = _localized_or_raw(tr, f"gui.joint.basis.{raw}", raw)
    if named != raw:
        return named
    return _localized_or_raw(tr, f"gui.shear.configuration.{raw}", raw)


def shear_missing_label(tr: Translator, code: str) -> str:
    if code.startswith(_FSU_MISSING_PREFIX):
        status = code[len(_FSU_MISSING_PREFIX):]
        return _localized_or_raw(tr, f"gui.shear.missing.{status}", code)
    return _localized_or_raw(tr, f"gui.shear.missing.{code}", code)


def code_label(tr: Translator, code: str, *, warning: bool) -> str:
    family = "warning" if warning else "missing"
    joint_key = f"gui.joint.{family}.{code.replace(':', '.')}"
    joint_label = _localized_or_raw(tr, joint_key, code)
    if joint_label != code:
        return joint_label
    if warning:
        return _localized_or_raw(tr, f"gui.shear.warning.{code}", code)
    return shear_missing_label(tr, code)


def check_detail_lines(tr: Translator, row: JointCheckRow) -> tuple[str, ...]:
    details = dict(row.details)
    method = row.method_id if row.method_id else tr("gui.joint.method.none")
    revision = details.get("method_revision")
    if revision is None:
        lines = [tr("gui.joint.tooltip.method_unknown", method=method)]
    else:
        lines = [
            tr(
                "gui.joint.tooltip.method",
                method=method,
                revision=revision,
            )
        ]
    configuration = details.get("configuration")
    if configuration is None and row.kind in _AXIAL_KINDS:
        configuration_label = None
    elif configuration is None:
        configuration_label = tr("gui.shear.configuration.none")
    else:
        configuration_label = _localized_or_raw(
    tr,
            f"gui.shear.configuration.{configuration}",
            configuration,
        )
    if configuration_label is not None:
        lines.append(
            tr(
                "gui.shear.tooltip.configuration",
                configuration=configuration_label,
            )
        )
    thread = details.get("thread_in_shear_plane")
    if thread == "yes":
        lines.append(tr("gui.shear.tooltip.thread_yes"))
    elif thread == "no":
        lines.append(tr("gui.shear.tooltip.thread_no"))
    area = details.get("shear_area_mm2")
    if area is not None:
        lines.append(tr("gui.shear.tooltip.area", area=_six_digits(area)))
    fsu = details.get("fsu_mpa")
    if fsu is not None:
        lines.append(tr("gui.shear.tooltip.fsu", fsu=_six_digits(fsu)))
    for key, message_key in (
        ("edge_distance_ratio", "gui.joint.detail.edge_distance_ratio"),
        ("thickness_diameter_ratio", "gui.joint.detail.thickness_diameter_ratio"),
        ("fbru_mpa", "gui.joint.detail.fbru"),
        ("shear_out_length_mm", "gui.joint.detail.shear_out_length"),
        ("edge_force_n", "gui.joint.detail.edge_force"),
        ("gross_area_mm2", "gui.joint.detail.gross_area"),
        ("hole_area_mm2", "gui.joint.detail.hole_area"),
        ("net_area_mm2", "gui.joint.detail.net_area"),
        ("hole_fraction", "gui.joint.detail.hole_fraction"),
        ("governing_fasteners", "gui.joint.detail.governing_fasteners"),
        ("reduction_factor", "gui.joint.detail.reduction_factor"),
        ("ftu_mpa", "gui.joint.detail.ftu"),
        ("tension_capacity_n", "gui.joint.detail.tension_capacity"),
        ("preload_max_n", "gui.joint.detail.preload_max"),
        ("preload_min_n", "gui.joint.detail.preload_min"),
        ("equivalent_stress_mpa", "gui.joint.detail.equivalent_stress"),
        ("fty_mpa", "gui.joint.detail.fty"),
        ("stress_amplitude_mpa", "gui.joint.detail.stress_amplitude"),
        ("joint_load_fraction", "gui.joint.detail.joint_load_fraction"),
        ("separation_load_n", "gui.joint.detail.separation_load"),
        ("rupture_load_n", "gui.joint.detail.rupture_load"),
        ("heel_axis", "gui.joint.detail.heel_axis"),
        ("shear_ratio", "gui.joint.detail.shear_ratio"),
        ("tension_ratio", "gui.joint.detail.tension_ratio"),
    ):
        value = details.get(key)
        if value is not None:
            shown = value if key in _TEXT_DETAILS else _six_digits(value)
            lines.append(tr(message_key, value=shown))
    for key, message_key, prefix in (
        ("tension_mode", "gui.joint.detail.tension_mode", "gui.enum.tension_mode."),
        (
            "tightening_condition",
            "gui.joint.detail.tightening_condition",
            "gui.enum.tightening_condition.",
        ),
        (
            "crushing_criterion",
            "gui.joint.detail.crushing_criterion",
            "gui.enum.crushing_criterion.",
        ),
        ("length_rule", "gui.joint.detail.length_rule", "gui.enum.shear_out_length_rule."),
        ("geometry", "gui.joint.detail.geometry", "gui.enum.net_section_geometry."),
        (
            "tension_source",
            "gui.joint.detail.tension_source",
            "gui.enum.net_section_tension_source.",
        ),
        (
            "reduction_source",
            "gui.joint.detail.reduction_source",
            "gui.enum.net_section_reduction_source.",
        ),
    ):
        raw = details.get(key)
        if raw is not None:
            lines.append(
                tr(message_key, value=_localized_or_raw(tr, f"{prefix}{raw}", raw))
            )
    if details.get("fsu_estimated") == "yes":
        lines.append(tr("gui.joint.detail.fsu_estimated"))
    basis = details.get("applicability_basis")
    if basis is not None:
        lines.append(
            tr(
                "gui.joint.detail.applicability_basis",
                value=_basis_label(tr, basis),
            )
        )
    if row.missing_inputs:
        lines.append(
            tr(
                "gui.shear.tooltip.missing",
                items=", ".join(
                    code_label(tr, code, warning=False) for code in row.missing_inputs
                ),
            )
        )
    if row.warnings:
        lines.append(
            tr(
                "gui.shear.tooltip.warnings",
                items=", ".join(
                    code_label(tr, code, warning=True) for code in row.warnings
                ),
            )
        )
    return tuple(lines)
