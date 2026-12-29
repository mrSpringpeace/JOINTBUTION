"""Headless validation and deterministic solve entry points."""

from __future__ import annotations

import argparse
import io
import json
import os
import sys
from functools import partial
from pathlib import Path

from jointbution import __version__
from jointbution.core import (
    AssessmentCheckKind,
    EdgeShearOutResult,
    EnvelopeCaseResult,
    FastenerInteractionResult,
    FastenerShearPlaneResult,
    FastenerShearResult,
    FastenerTensionResult,
    JointAssessment,
    JointCheckResult,
    JointEnvelope,
    NetSectionResult,
    PreloadedBoltResult,
    ProjectDocument,
    Quantity,
    build_envelope,
    result_reserve_factor,
)
from jointbution.core.errors import DomainError
from jointbution.i18n import DEFAULT_LOCALE, SUPPORTED_LOCALES, translate
from jointbution.io.allowable_library_json import load_allowable_library
from jointbution.io.atomic import write_bytes_atomically
from jointbution.io.errors import LegacyNytError, NytxError
from jointbution.io.legacy_nyt import import_legacy_nyt
from jointbution.io.project_json import assessment_identity, load_nytx, save_nytx
from jointbution.io.result_json import dumps_result_json
from jointbution.orchestration import (
    FrozenResultBundle,
    assess_joint_bundle,
    assess_load_sets,
    axial_loads_for_load_set,
    document_for_load_set,
    embed_allowable_snapshot,
    load_set_ids,
    load_set_temperature,
    solve_bundle,
    solve_load_sets,
    validate_document,
    with_load_case,
)
from jointbution.reporting.csv_export import render_csv
from jointbution.reporting.html import render_html
from jointbution.reporting.model import solved_report


def _configure_utf8_streams() -> None:
    """Keep redirected CLI output deterministic across Windows code pages."""

    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(encoding="utf-8", errors="strict")


def _peek_locale(argv: list[str]) -> str:
    """Read a global ``--language`` that appears before the subcommand."""

    locale = DEFAULT_LOCALE
    index = 0
    while index < len(argv):
        token = argv[index]
        if token == "--language":
            if index + 1 < len(argv) and argv[index + 1] in SUPPORTED_LOCALES:
                locale = argv[index + 1]
            index += 2
            continue
        if token.startswith("--language="):
            candidate = token.split("=", 1)[1]
            if candidate in SUPPORTED_LOCALES:
                locale = candidate
            index += 1
            continue
        if token.startswith("-"):
            index += 1
            continue
        break
    return locale


def _build_parser(locale: str) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="jointbution",
        description=translate(locale, "cli.parser.description"),
    )
    parser.add_argument(
        "--version",
        action="store_true",
        help=translate(locale, "cli.parser.version_help"),
    )
    parser.add_argument(
        "--language",
        choices=SUPPORTED_LOCALES,
        default=DEFAULT_LOCALE,
        help=translate(locale, "cli.parser.language_help"),
    )
    subparsers = parser.add_subparsers(dest="command")
    validate = subparsers.add_parser(
        "validate",
        help=translate(locale, "cli.parser.validate_help"),
    )
    validate.add_argument("path", help=translate(locale, "cli.parser.path_help"))
    solve = subparsers.add_parser(
        "solve",
        help=translate(locale, "cli.parser.solve_help"),
    )
    solve.add_argument("path", help=translate(locale, "cli.parser.path_help"))
    assess = subparsers.add_parser(
        "assess",
        help=translate(locale, "cli.parser.assess_help"),
    )
    assess.add_argument("path", help=translate(locale, "cli.parser.assess_path_help"))
    report = subparsers.add_parser(
        "report",
        help=translate(locale, "cli.parser.report_help"),
    )
    report.add_argument("path", help=translate(locale, "cli.parser.path_help"))
    report.add_argument(
        "--output",
        required=True,
        help=translate(locale, "cli.parser.report_output_help"),
    )
    import_library = subparsers.add_parser(
        "import-library",
        help=translate(locale, "cli.parser.import_library_help"),
    )
    import_library.add_argument(
        "source",
        help=translate(locale, "cli.parser.import_library_source_help"),
    )
    import_library.add_argument(
        "library",
        help=translate(locale, "cli.parser.import_library_library_help"),
    )
    import_library.add_argument(
        "--output",
        required=True,
        help=translate(locale, "cli.parser.import_library_output_help"),
    )
    import_library.add_argument(
        "--snapshot-id",
        required=True,
        dest="snapshot_id",
        help=translate(locale, "cli.parser.import_library_snapshot_id_help"),
    )
    import_nyt = subparsers.add_parser(
        "import-nyt",
        help=translate(locale, "cli.parser.import_nyt_help"),
    )
    import_nyt.add_argument("source", help=translate(locale, "cli.parser.import_nyt_source_help"))
    import_nyt.add_argument(
        "--output",
        required=True,
        help=translate(locale, "cli.parser.import_nyt_output_help"),
    )
    import_nyt.add_argument(
        "--project-id",
        required=True,
        dest="project_id",
        help=translate(locale, "cli.parser.import_nyt_project_id_help"),
    )
    import_nyt.add_argument(
        "--name",
        default=None,
        help=translate(locale, "cli.parser.import_nyt_name_help"),
    )
    import_nyt.add_argument(
        "--encoding",
        choices=("cp1250", "cp852", "utf-8"),
        default="cp1250",
        help=translate(locale, "cli.parser.import_nyt_encoding_help"),
    )
    return parser


def _exit_code(code: str) -> int:
    if code in {"INVALID_JSON", "INVALID_ENCODING"}:
        return 2
    if code == "INVALID_FORMAT":
        return 3
    if code == "UNSUPPORTED_SCHEMA_VERSION":
        return 4
    if code == "UNSUPPORTED_METHOD":
        return 5
    return 1


def _print_coded(code: str, message: str) -> None:
    # Error codes before the colon are a machine interface and stay in source.
    print(f"{code}: {message}", file=sys.stderr)


def _input_file(path_text: str, locale: str) -> Path | None:
    path = Path(path_text)
    if not path.exists():
        _print_coded(
            "FILE_NOT_FOUND",
            translate(locale, "cli.error.file_not_found", path=path_text),
        )
        return None
    if not path.is_file():
        _print_coded(
            "NOT_A_FILE",
            translate(locale, "cli.error.not_a_file", path=path_text),
        )
        return None
    return path


def _print_domain_error(locale: str, exc: DomainError | NytxError | LegacyNytError) -> None:
    print(
        translate(locale, "cli.error.envelope", code=exc.code, detail=str(exc)),
        file=sys.stderr,
    )


def _import_library_input(path_text: str, locale: str) -> Path | None:
    path = Path(path_text)
    if not path.exists():
        _print_coded(
            "FILE_NOT_FOUND",
            translate(locale, "cli.import_library.error.file_not_found"),
        )
        return None
    if not path.is_file():
        _print_coded(
            "NOT_A_FILE",
            translate(locale, "cli.import_library.error.not_a_file"),
        )
        return None
    return path


def _source_file(path_text: str, locale: str) -> Path | None:
    path = Path(path_text)
    if not path.exists():
        _print_coded(
            "FILE_NOT_FOUND",
            translate(locale, "cli.import_nyt.error.file_not_found"),
        )
        return None
    if not path.is_file():
        _print_coded(
            "NOT_A_FILE",
            translate(locale, "cli.import_nyt.error.not_a_file"),
        )
        return None
    return path


def _same_resolved_path(left: Path, right: Path) -> bool:
    return os.path.normcase(str(left.resolve())) == os.path.normcase(str(right.resolve()))


def _command_import_library(
    source_text: str,
    library_text: str,
    output_text: str,
    snapshot_id: str,
    locale: str,
) -> int:
    source = _import_library_input(source_text, locale)
    if source is None:
        return 1
    library = _import_library_input(library_text, locale)
    if library is None:
        return 1
    output = Path(output_text)
    # The library is an input. Replacing it with the target would modify it.
    if _same_resolved_path(source, output) or _same_resolved_path(library, output):
        _print_coded(
            "IDENTICAL_SOURCE_TARGET",
            translate(locale, "cli.import_library.error.identical_source_target"),
        )
        return 1
    try:
        document = load_nytx(source)
        snapshot = load_allowable_library(library, snapshot_id=snapshot_id)
        embedded = embed_allowable_snapshot(document, snapshot)
        save_nytx(embedded, output)
    except (NytxError, DomainError) as exc:
        _print_domain_error(locale, exc)
        return _exit_code(exc.code)
    except OSError:
        _print_coded(
            "UNWRITABLE_TARGET",
            translate(locale, "cli.import_library.error.unwritable_target"),
        )
        return 1
    print(
        translate(
            locale,
            "cli.import_library.ok",
            allowable_count=len(snapshot.allowables),
            library_id=snapshot.library_id,
            library_revision=snapshot.library_revision,
        )
    )
    return 0


def _command_import_nyt(
    source_text: str,
    output_text: str,
    project_id: str,
    project_name: str | None,
    encoding: str,
    locale: str,
) -> int:
    source = _source_file(source_text, locale)
    if source is None:
        return 1
    output = Path(output_text)
    if _same_resolved_path(source, output):
        _print_coded(
            "IDENTICAL_SOURCE_TARGET",
            translate(locale, "cli.import_nyt.error.identical_source_target"),
        )
        return 1
    try:
        imported = import_legacy_nyt(
            source,
            project_id=project_id,
            project_name=project_name,
            encoding=encoding,
        )
        save_nytx(imported.document, output)
    except (LegacyNytError, NytxError, DomainError) as exc:
        _print_domain_error(locale, exc)
        return _exit_code(exc.code)
    except OSError:
        _print_coded(
            "UNWRITABLE_TARGET",
            translate(locale, "cli.import_nyt.error.unwritable_target"),
        )
        return 1
    print(
        translate(
            locale,
            "cli.import_nyt.ok",
            fastener_count=imported.report.fastener_count,
            force_count=imported.report.force_count,
            moment_count=len(imported.document.analysis_input.free_moments),
        )
    )
    return 0


def _command_validate(path_text: str, locale: str) -> int:
    path = _input_file(path_text, locale)
    if path is None:
        return 1
    try:
        document = load_nytx(path)
        validate_document(document)
    except (NytxError, DomainError) as exc:
        _print_domain_error(locale, exc)
        return _exit_code(exc.code)
    print(translate(locale, "cli.validate.ok"))
    return 0


def _command_solve(path_text: str, locale: str) -> int:
    path = _input_file(path_text, locale)
    if path is None:
        return 1
    try:
        document = load_nytx(path)
    except NytxError as exc:
        _print_domain_error(locale, exc)
        return _exit_code(exc.code)
    identifiers = load_set_ids(document)
    if len(identifiers) <= 1:
        try:
            target = (
                document_for_load_set(document, identifiers[0]) if identifiers else document
            )
            bundle = solve_bundle(target)
        except DomainError as exc:
            _print_domain_error(locale, exc)
            return _exit_code(exc.code)
        sys.stdout.write(dumps_result_json(bundle))
        return 0
    try:
        run = solve_load_sets(document)
    except DomainError as exc:
        _print_domain_error(locale, exc)
        return _exit_code(exc.code)
    payload: list[dict[str, object]] = []
    for entry in run.entries:
        result: object = None
        if entry.bundle is not None:
            result = json.loads(dumps_result_json(entry.bundle))
        payload.append(
            {
                "load_set_id": entry.load_set_id,
                "kind": entry.kind,
                "error_code": entry.error_code,
                "error_message": entry.error_message,
                "result": result,
            }
        )
    sys.stdout.write(json.dumps(payload, indent=2, ensure_ascii=False, allow_nan=False) + "\n")
    return 0


def _canonical_float(quantity: Quantity | None, unit: str) -> float | None:
    if quantity is None:
        return None
    return quantity.convert_to(unit).value


def _configuration_text(configuration: object) -> str | None:
    if configuration is None:
        return None
    value = getattr(configuration, "value", None)
    if not isinstance(value, str):
        return None
    return value


def _nasa_plane_report(plane: FastenerShearPlaneResult) -> dict[str, object]:
    return {
        "shear_plane_id": plane.shear_plane_id,
        "thread_in_shear_plane": plane.thread_in_shear_plane,
        "plane_load_n": _canonical_float(plane.plane_load, "N"),
        "shear_area_mm2": _canonical_float(plane.shear_area, "mm**2"),
        "fsu_mpa": _canonical_float(plane.fsu, "MPa"),
        "allowable_load_n": _canonical_float(plane.allowable_load, "N"),
        "reserve_factor": plane.reserve_factor,
    }


def _enum_text(value: object) -> str | None:
    if value is None:
        return None
    text = getattr(value, "value", None)
    if not isinstance(text, str):
        return None
    return text


def _check_details(
    result: JointCheckResult,
) -> dict[str, object]:
    if isinstance(result, FastenerShearResult):
        return {
            "configuration": _configuration_text(result.configuration),
            "governing_shear_plane_id": result.governing_shear_plane_id,
            "planes": [_nasa_plane_report(plane) for plane in result.planes],
        }
    if isinstance(result, EdgeShearOutResult):
        return {
            "configuration": _configuration_text(result.configuration),
            "hole_diameter_mm": _canonical_float(result.hole_diameter, "mm"),
            "e_over_d": result.edge_distance_ratio,
            "length_rule": _enum_text(result.length_rule),
            "shear_out_length_mm": _canonical_float(result.shear_out_length, "mm"),
            "edge_force_n": _canonical_float(result.edge_force, "N"),
            "fsu_mpa": _canonical_float(result.fsu, "MPa"),
            "fsu_estimated": result.fsu_estimated,
            "allowable_load_n": _canonical_float(result.allowable_load, "N"),
            "reserve_factor": result.reserve_factor,
        }
    if isinstance(result, NetSectionResult):
        return {
            "configuration": _configuration_text(result.configuration),
            "geometry": _enum_text(result.geometry),
            "net_area_mm2": _canonical_float(result.net_area, "mm**2"),
            "hole_fraction": result.hole_fraction,
            "governing_fasteners": list(result.governing_fastener_ids),
            "reduction_source": _enum_text(result.reduction_source),
            "reduction_factor": result.reduction_factor,
            "ftu_mpa": _canonical_float(result.ftu, "MPa"),
            "tension_source": _enum_text(result.tension_source),
            "tension_load_n": _canonical_float(result.tension_load, "N"),
            "allowable_load_n": _canonical_float(result.allowable_load, "N"),
            "reserve_factor": result.reserve_factor,
        }
    if isinstance(result, FastenerTensionResult):
        return {
            "tension_n": _canonical_float(result.tension, "N"),
            "heel_axis_id": result.heel_axis_id,
            "tension_capacity_n": _canonical_float(result.tension_capacity, "N"),
            "capacity_allowable_ids": list(result.capacity_allowable_ids),
            "preload_max_n": _canonical_float(result.preload_max, "N"),
            "joint_load_fraction": result.joint_load_fraction,
            "separation_load_n": _canonical_float(result.separation_load, "N"),
            "rupture_load_n": _canonical_float(result.rupture_load, "N"),
            "allowable_load_n": _canonical_float(result.allowable_load, "N"),
            "mode": result.mode,
            "reserve_factor": result.reserve_factor,
        }
    if isinstance(result, FastenerInteractionResult):
        return {
            "governing_shear_plane_id": result.governing_shear_plane_id,
            "planes": [
                {
                    "shear_plane_id": plane.shear_plane_id,
                    "thread_in_shear_plane": plane.thread_in_shear_plane,
                    "shear_ratio": plane.shear_ratio,
                    "tension_ratio": plane.tension_ratio,
                    "reserve_factor": plane.reserve_factor,
                }
                for plane in result.planes
            ],
            "reserve_factor": result.reserve_factor,
        }
    if isinstance(result, PreloadedBoltResult):
        unit = "MPa" if result.check.kind is AssessmentCheckKind.BOLT_TIGHTENING else "N"
        return {
            "preload_max_n": _canonical_float(result.preload_max, "N"),
            "preload_min_n": _canonical_float(result.preload_min, "N"),
            "unit": unit,
            "demand": _canonical_float(result.demand, unit),
            "capacity": _canonical_float(result.capacity, unit),
            "mode": result.mode,
            "layer_id": result.location,
            "strength_allowable_ids": list(result.strength_ids),
            "open_inputs": list(result.open_inputs),
            "stress_amplitude_mpa": _canonical_float(result.stress_amplitude, "MPa"),
            "reserve_factor": result.reserve_factor,
        }
    return {
        "configuration": _configuration_text(result.configuration),
        "bearing_load_n": _canonical_float(result.bearing_load, "N"),
        "thickness_mm": _canonical_float(result.thickness, "mm"),
        "diameter_mm": _canonical_float(result.diameter, "mm"),
        "hole_diameter_mm": _canonical_float(result.hole_diameter, "mm"),
        "edge_distance_mm": _canonical_float(result.edge_distance, "mm"),
        "e_over_d": result.edge_distance_ratio,
        "t_over_d": result.thickness_diameter_ratio,
        "fbru_mpa": _canonical_float(result.fbru, "MPa"),
        "allowable_load_n": _canonical_float(result.allowable_load, "N"),
        "reserve_factor": result.reserve_factor,
        "fbru_allowable_ids": list(result.fbru_allowable_ids),
    }


def _check_report(
    result: JointCheckResult,
) -> dict[str, object]:
    check = result.check
    return {
        "check_id": check.check_id,
        "kind": check.kind.value,
        "subject_id": check.subject_id,
        "required": check.required,
        "applicability_basis": check.applicability_basis,
        "method_id": check.method_id,
        "method_revision": check.method_revision,
        "applicability": check.applicability.value,
        "evaluation": check.evaluation.value,
        "missing_inputs": list(check.missing_inputs),
        "warnings": list(check.warnings),
        "sources": [
            {
                "source_id": source.source_id,
                "revision": source.revision,
                "locator": source.locator,
            }
            for source in check.sources
        ],
        "governing_reserve_factor": result_reserve_factor(result),
        "details": _check_details(result),
    }


def _checks_for(assessment: JointAssessment | None) -> list[dict[str, object]]:
    if assessment is None:
        return []
    return [_check_report(item) for item in assessment.ordered_results()]


def _assessment_report_json(
    document: ProjectDocument,
    envelope: JointEnvelope,
    solved: tuple[tuple[str, str, FrozenResultBundle | None, str | None], ...],
) -> str:
    """One deterministic report. It is not a persisted file schema.

    Report version 5 adds ``assessment_hash``, ``library_snapshots``, the
    ``sources`` of every check, ``tension_assessed`` and the temperature of
    every load set. ``input_hash`` covers only the force distribution, so it
    is the same for two projects with different allowables. ``checks`` are
    those of the first load set; ``cases`` holds every set. A
    document with no load cases is one implicit set whose id is ``""``.
    Header ``completeness`` and ``verdict`` are the envelope, so a missing
    combination is not a top-level pass. Numbers in ``details`` are
    canonical-unit floats or null. Enumeration values are their strings.
    The text is not localized.
    """

    first_bundle = next((bundle for _, _, bundle, _ in solved if bundle is not None), None)
    if first_bundle is None:
        input_hash = ""
        method_id = document.analysis_settings.method_id
        method_revision = document.analysis_settings.method_revision
    else:
        input_hash = first_bundle.request.input_hash
        method_id = first_bundle.request.method_id
        method_revision = first_bundle.request.method_revision
    identity = assessment_identity(document)
    first_assessment = envelope.cases[0].assessment if envelope.cases else None
    cases: list[dict[str, object]] = []
    for (load_set_id, _kind, bundle, solve_error), case in zip(
        solved,
        envelope.cases,
        strict=True,
    ):
        error_code = solve_error if solve_error is not None else case.error_code
        temperature = load_set_temperature(document, load_set_id) if load_set_id else None
        cases.append(
            {
                "load_set_id": load_set_id,
                "input_hash": "" if bundle is None else bundle.request.input_hash,
                "error_code": error_code,
                "design_temperature_k": (
                    None
                    if temperature is None
                    else _canonical_float(temperature.value, "K")
                ),
                "design_temperature_origin": None if temperature is None else temperature.origin,
                "checks": _checks_for(case.assessment),
            }
        )
    payload: dict[str, object] = {
        "format": "jointbution.assessment_report",
        "report_version": 6,
        "application_version": __version__,
        "project_id": document.project.project_id,
        "input_revision": document.input_revision,
        "input_hash": input_hash,
        "assessment_hash": identity.assessment_hash,
        "library_snapshots": [
            {
                "snapshot_id": item.snapshot_id,
                "library_id": item.library_id,
                "library_revision": item.library_revision,
                "content_sha256": item.content_sha256,
            }
            for item in identity.snapshots
        ],
        "analysis_method_id": method_id,
        "analysis_method_revision": method_revision,
        "check_set": None if envelope.check_set is None else envelope.check_set.value,
        "completeness": envelope.completeness.value,
        "verdict": envelope.verdict.value,
        "tension_assessed": any(
            case.assessment is not None and case.assessment.tension_assessed
            for case in envelope.cases
        ),
        "checks": _checks_for(first_assessment),
        "load_sets": [
            {"load_set_id": load_set_id, "kind": kind}
            for load_set_id, kind, _bundle, _error in solved
        ],
        "envelope": {
            "completeness": envelope.completeness.value,
            "verdict": envelope.verdict.value,
            "rows": [
                {
                    "check_id": row.check_id,
                    "required": row.required,
                    "governing_load_set_id": row.governing_load_set_id,
                    "min_reserve_factor": row.min_reserve_factor,
                    "failing": list(row.failing_load_set_ids),
                    "incomplete": list(row.incomplete_load_set_ids),
                }
                for row in envelope.rows
            ],
        },
        "cases": cases,
    }
    return json.dumps(payload, indent=2, ensure_ascii=False, allow_nan=False) + "\n"


def _command_assess(path_text: str, locale: str) -> int:
    path = _input_file(path_text, locale)
    if path is None:
        return 1
    try:
        document = load_nytx(path)
        validate_document(document)
    except (NytxError, DomainError) as exc:
        _print_domain_error(locale, exc)
        return _exit_code(exc.code)
    identifiers = load_set_ids(document)
    if len(identifiers) <= 1:
        load_set_id = identifiers[0] if identifiers else ""
        try:
            # A project without cases is one case, so missing loads are an
            # EMPTY_LOAD_SET here as in the window and in the report.
            cased = with_load_case(document)
            case_id = load_set_ids(cased)[0]
            target = document_for_load_set(cased, case_id)
            bundle = solve_bundle(target)
            assessment = assess_joint_bundle(
                target, bundle, axial_loads_for_load_set(cased, case_id)
            )
        except DomainError as exc:
            _print_domain_error(locale, exc)
            return _exit_code(exc.code)
        solved: tuple[tuple[str, str, FrozenResultBundle | None, str | None], ...] = (
            (load_set_id, "case", bundle, None),
        )
        envelope = build_envelope(
            (
                EnvelopeCaseResult(
                    load_set_id=load_set_id,
                    assessment=assessment,
                    error_code=None,
                ),
            )
        )
        sys.stdout.write(_assessment_report_json(document, envelope, solved))
        return 0
    try:
        run = solve_load_sets(document)
        envelope = assess_load_sets(document, run)
        if all(entry.bundle is None for entry in run.entries):
            # Nothing was solved, so the first error is raised as for one set.
            solve_bundle(document_for_load_set(document, run.entries[0].load_set_id))
    except DomainError as exc:
        _print_domain_error(locale, exc)
        return _exit_code(exc.code)
    every_set = tuple(
        (entry.load_set_id, str(entry.kind), entry.bundle, entry.error_code)
        for entry in run.entries
    )
    sys.stdout.write(_assessment_report_json(document, envelope, every_set))
    return 0


def _command_report(path_text: str, output_text: str, locale: str) -> int:
    path = _input_file(path_text, locale)
    if path is None:
        return 1
    output = Path(output_text)
    # The suffix check also keeps the project itself from being overwritten.
    if output.suffix.lower() not in {".html", ".csv"}:
        _print_coded(
            "UNSUPPORTED_REPORT_FORMAT",
            translate(locale, "cli.report.error.unsupported_format"),
        )
        return 1
    try:
        document = load_nytx(path)
        validate_document(document)
        report = solved_report(document)
    except (NytxError, DomainError) as exc:
        _print_domain_error(locale, exc)
        return _exit_code(exc.code)
    if output.suffix.lower() == ".csv":
        payload = render_csv(report, language=locale).encode("utf-8-sig")
    else:
        payload = render_html(report, partial(translate, locale), language=locale).encode("utf-8")
    try:
        write_bytes_atomically(output, payload)
    except OSError:
        _print_coded(
            "UNWRITABLE_TARGET",
            translate(locale, "cli.report.error.unwritable_target"),
        )
        return 1
    print(translate(locale, "cli.report.ok"))
    return 0


def main(argv: list[str] | None = None) -> int:
    _configure_utf8_streams()
    args_list = list(sys.argv[1:] if argv is None else argv)
    parser = _build_parser(_peek_locale(args_list))
    args = parser.parse_args(args_list)
    if args.version:
        print(__version__)
        return 0
    locale: str = args.language
    if args.command == "validate":
        return _command_validate(args.path, locale)
    if args.command == "solve":
        return _command_solve(args.path, locale)
    if args.command == "assess":
        return _command_assess(args.path, locale)
    if args.command == "report":
        return _command_report(args.path, args.output, locale)
    if args.command == "import-library":
        return _command_import_library(
            args.source,
            args.library,
            args.output,
            args.snapshot_id,
            locale,
        )
    if args.command == "import-nyt":
        return _command_import_nyt(
            args.source,
            args.output,
            args.project_id,
            args.name,
            args.encoding,
            locale,
        )
    parser.print_help(sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
