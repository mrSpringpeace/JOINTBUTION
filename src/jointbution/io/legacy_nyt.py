"""Read-only parser and converter for the bounded legacy ``.nyt`` grammar.

Canonical printed units are mm, N, MPa, N*mm and degrees. The adapter never
writes ``.nyt``. Encoding is explicit; CP1250 and CP852 are not guessed.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from pathlib import Path

from jointbution.core.definition import (
    FreeMomentDefinition,
    PlanarForceDefinition,
    RigidPlanarDefinition,
    RigidPlanarFastenerDefinition,
)
from jointbution.core.enums import Provenance, UnitSystem
from jointbution.core.legacy import (
    LEGACY_NYT_ENCODINGS,
    LEGACY_NYT_FORMAT_ID,
    LEGACY_NYT_MAPPING_REVISION,
    LEGACY_R0_METHOD_ID,
    LEGACY_R0_METHOD_REVISION,
    LegacyNytFastenerRecord,
    LegacyNytForceRecord,
    LegacyNytSnapshot,
)
from jointbution.core.project import AnalysisSettings, Project, ProjectDocument
from jointbution.core.quantities import Quantity
from jointbution.io.errors import (
    LegacyNytBomError,
    LegacyNytConversionError,
    LegacyNytDecodeError,
    LegacyNytError,
    LegacyNytNulError,
    LegacyNytParseError,
    LegacyNytSizeError,
    LegacyNytSuffixError,
)

_UTF8_BOM = b"\xef\xbb\xbf"
_MAX_BYTES = 10 * 1024 * 1024
_NYT_SUFFIX = ".nyt"
_ASCII_INTEGER = re.compile(r"^[+-]?\d+$")
_ASCII_NUMBER = re.compile(r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$")
_NON_FINITE_NAMES = frozenset(
    {
        "nan",
        "+nan",
        "-nan",
        "inf",
        "+inf",
        "-inf",
        "infinity",
        "+infinity",
        "-infinity",
    }
)
_FASTENER_GEOMETRY_FIELDS = (
    "diameter_mm",
    "x_mm",
    "y_mm",
    "fastener_ultimate_mpa",
    "fastener_modulus_mpa",
    "shear_plane_count",
)
_FASTENER_MEMBER_FIELDS = (
    "member_1_total_thickness_mm",
    "member_1_ultimate_mpa",
    "member_1_modulus_mpa",
    "member_2_thickness_mm",
    "member_2_ultimate_mpa",
    "member_2_modulus_mpa",
    "raw_flag",
)
_FORCE_FIELDS = (
    "magnitude_n",
    "application_x_mm",
    "application_y_mm",
    "angle_deg",
)
_PRESERVED_WARNING_FIELDS = (
    "fastener_ultimate_mpa",
    "fastener_modulus_mpa",
    "member_1_total_thickness_mm",
    "member_1_ultimate_mpa",
    "member_1_modulus_mpa",
    "member_2_thickness_mm",
    "member_2_ultimate_mpa",
    "member_2_modulus_mpa",
)
_MESSAGE_SEVERITIES = frozenset({"warning", "info"})


@dataclass(frozen=True, slots=True)
class LegacyNytImportMessage:
    """One stable, path-free import diagnostic."""

    code: str
    severity: str
    field: str | None = None
    record_id: str | None = None

    def __post_init__(self) -> None:
        if (
            not isinstance(self.code, str)
            or self.code.strip() == ""
            or self.code != self.code.strip()
        ):
            raise LegacyNytError(
                "INVALID_MESSAGE_CODE",
                "message code must be a non-empty token.",
            )
        if self.severity not in _MESSAGE_SEVERITIES:
            raise LegacyNytError(
                "INVALID_MESSAGE_SEVERITY",
                "message severity must be 'warning' or 'info'.",
            )
        if self.field is not None and (
            not isinstance(self.field, str) or self.field.strip() == ""
        ):
            raise LegacyNytError(
                "INVALID_MESSAGE_FIELD",
                "message field must be None or non-empty.",
            )
        if self.record_id is not None and (
            not isinstance(self.record_id, str) or self.record_id.strip() == ""
        ):
            raise LegacyNytError(
                "INVALID_MESSAGE_RECORD",
                "message record_id must be None or non-empty.",
            )


@dataclass(frozen=True, slots=True)
class LegacyNytImportReport:
    """Deterministic conversion report. Counts and codes only; no paths."""

    encoding: str
    fastener_count: int
    force_count: int
    method_id: str
    method_revision: str
    messages: tuple[LegacyNytImportMessage, ...]


@dataclass(frozen=True, slots=True)
class LegacyNytImportResult:
    """Solve-ready project together with the import report."""

    document: ProjectDocument
    report: LegacyNytImportReport


class _LineCursor:
    def __init__(self, lines: tuple[tuple[int, str], ...]) -> None:
        self._lines = lines
        self._index = 0

    def remaining(self) -> int:
        return len(self._lines) - self._index

    def next_line(self, field: str, *, allow_blank: bool = False) -> tuple[int, str]:
        if self._index >= len(self._lines):
            line = self._lines[-1][0] + 1 if self._lines else 1
            raise LegacyNytParseError(
                "MISSING_LINE",
                f"line {line}, field {field}: missing line.",
                line=line,
                field=field,
            )
        line_no, text = self._lines[self._index]
        self._index += 1
        if not allow_blank and text.strip() == "":
            raise LegacyNytParseError(
                "BLANK_LINE",
                f"line {line_no}, field {field}: blank structural line.",
                line=line_no,
                field=field,
            )
        return line_no, text

    def extra_nonblank(self) -> tuple[int, str] | None:
        for line_no, text in self._lines[self._index :]:
            if text.strip() != "":
                return line_no, text
        return None


def _generated_id(prefix: str, index: int) -> str:
    return f"{prefix}{index:03d}"


def _is_ascii(token: str) -> bool:
    return all(ord(char) < 128 for char in token)


def _parse_error(code: str, line: int, field: str, detail: str) -> LegacyNytParseError:
    return LegacyNytParseError(
        code,
        f"line {line}, field {field}: {detail}",
        line=line,
        field=field,
    )


def _tokens(text: str) -> list[str]:
    return text.split()


def _require_token_count(
    tokens: list[str],
    expected: int,
    *,
    line: int,
    field: str,
) -> None:
    if len(tokens) != expected:
        raise _parse_error(
            "WRONG_TOKEN_COUNT",
            line,
            field,
            f"expected {expected} tokens, got {len(tokens)}.",
        )


def _parse_integer_token(token: str, *, line: int, field: str) -> int:
    if not _is_ascii(token):
        raise _parse_error("NON_ASCII_TOKEN", line, field, "numeric tokens must be ASCII.")
    if "," in token:
        raise _parse_error(
            "COMMA_DECIMAL",
            line,
            field,
            "comma decimal separators are not accepted.",
        )
    if token.casefold() in _NON_FINITE_NAMES:
        raise _parse_error("NON_FINITE_NUMBER", line, field, "NaN and Infinity are not accepted.")
    if not _ASCII_INTEGER.fullmatch(token):
        raise _parse_error("INVALID_INTEGER", line, field, "count must be an integer token.")
    value = int(token, 10)
    if value < 0:
        raise _parse_error("NEGATIVE_COUNT", line, field, "count must not be negative.")
    return value


def _parse_number_token(token: str, *, line: int, field: str) -> float:
    if not _is_ascii(token):
        raise _parse_error("NON_ASCII_TOKEN", line, field, "numeric tokens must be ASCII.")
    if "," in token:
        raise _parse_error(
            "COMMA_DECIMAL",
            line,
            field,
            "comma decimal separators are not accepted.",
        )
    if token.casefold() in _NON_FINITE_NAMES:
        raise _parse_error("NON_FINITE_NUMBER", line, field, "NaN and Infinity are not accepted.")
    if not _ASCII_NUMBER.fullmatch(token):
        raise _parse_error("INVALID_NUMBER", line, field, "token is not an ASCII decimal number.")
    value = float(token)
    if not math.isfinite(value):
        raise _parse_error("NON_FINITE_NUMBER", line, field, "NaN and Infinity are not accepted.")
    return value


def _decode_legacy_bytes(data: bytes, encoding: str) -> str:
    if not isinstance(data, bytes):
        raise LegacyNytError(
            "INVALID_TYPE",
            "legacy payload must be bytes.",
        )
    if len(data) > _MAX_BYTES:
        raise LegacyNytSizeError(
            "FILE_TOO_LARGE",
            "legacy payload exceeds 10 MiB.",
        )
    if b"\x00" in data:
        raise LegacyNytNulError("NUL_IN_FILE", "legacy payload contains a NUL byte.")
    if data.startswith(_UTF8_BOM):
        raise LegacyNytBomError("UTF8_BOM", "UTF-8 BOM is not accepted.")
    if encoding not in LEGACY_NYT_ENCODINGS:
        raise LegacyNytDecodeError(
            "UNSUPPORTED_ENCODING",
            "encoding must be cp1250, cp852 or utf-8.",
        )
    try:
        return data.decode(encoding, errors="strict")
    except UnicodeDecodeError as exc:
        raise LegacyNytDecodeError(
            "INVALID_ENCODING",
            f"bytes are not valid {encoding}.",
        ) from exc


def _numbered_content_lines(text: str) -> tuple[tuple[int, str], ...]:
    numbered = tuple((index, line) for index, line in enumerate(text.splitlines(), start=1))
    end = len(numbered)
    while end > 0 and numbered[end - 1][1].strip() == "":
        end -= 1
    return numbered[:end]


def parse_legacy_nyt_bytes(data: bytes, *, encoding: str = "cp1250") -> LegacyNytSnapshot:
    """Decode and parse a complete legacy payload into a semantic snapshot."""

    text = _decode_legacy_bytes(data, encoding)
    cursor = _LineCursor(_numbered_content_lines(text))
    if cursor.remaining() == 0:
        raise LegacyNytParseError(
            "MISSING_LINE",
            "line 1, field title: missing line.",
            line=1,
            field="title",
        )

    _title_line, title_text = cursor.next_line("title", allow_blank=True)
    title = title_text.strip()

    count_line, count_text = cursor.next_line("fastener_count")
    count_tokens = _tokens(count_text)
    _require_token_count(count_tokens, 1, line=count_line, field="fastener_count")
    fastener_count = _parse_integer_token(count_tokens[0], line=count_line, field="fastener_count")
    if fastener_count == 0:
        raise _parse_error(
            "EMPTY_FASTENER_GROUP",
            count_line,
            "fastener_count",
            "fastener count must be greater than zero.",
        )
    if cursor.remaining() < 2 * fastener_count + 2:
        raise _parse_error(
            "MISSING_LINE",
            count_line,
            "fastener_count",
            "file ends before the fastener records, force count and free moment.",
        )

    fasteners: list[LegacyNytFastenerRecord] = []
    for index in range(1, fastener_count + 1):
        geom_line, geom_text = cursor.next_line("fastener_geometry")
        geom_tokens = _tokens(geom_text)
        _require_token_count(
            geom_tokens,
            len(_FASTENER_GEOMETRY_FIELDS),
            line=geom_line,
            field="fastener_geometry",
        )
        geometry = {
            field: _parse_number_token(token, line=geom_line, field=field)
            for field, token in zip(_FASTENER_GEOMETRY_FIELDS, geom_tokens, strict=True)
        }
        if geometry["diameter_mm"] <= 0.0:
            raise _parse_error(
                "NONPOSITIVE_DIAMETER",
                geom_line,
                "diameter_mm",
                "diameter_mm must be greater than zero.",
            )
        if geometry["shear_plane_count"] <= 0.0:
            raise _parse_error(
                "NONPOSITIVE_SHEAR_PLANE_COUNT",
                geom_line,
                "shear_plane_count",
                "shear_plane_count must be greater than zero.",
            )

        member_line, member_text = cursor.next_line("fastener_members")
        member_tokens = _tokens(member_text)
        _require_token_count(
            member_tokens,
            len(_FASTENER_MEMBER_FIELDS),
            line=member_line,
            field="fastener_members",
        )
        member_numbers: dict[str, float] = {}
        raw_flag = ""
        for field, token in zip(_FASTENER_MEMBER_FIELDS, member_tokens, strict=True):
            if field == "raw_flag":
                raw_flag = token
            else:
                member_numbers[field] = _parse_number_token(token, line=member_line, field=field)
        fasteners.append(
            LegacyNytFastenerRecord(
                fastener_id=_generated_id("F", index),
                diameter_mm=geometry["diameter_mm"],
                x_mm=geometry["x_mm"],
                y_mm=geometry["y_mm"],
                fastener_ultimate_mpa=geometry["fastener_ultimate_mpa"],
                fastener_modulus_mpa=geometry["fastener_modulus_mpa"],
                shear_plane_count=geometry["shear_plane_count"],
                member_1_total_thickness_mm=member_numbers["member_1_total_thickness_mm"],
                member_1_ultimate_mpa=member_numbers["member_1_ultimate_mpa"],
                member_1_modulus_mpa=member_numbers["member_1_modulus_mpa"],
                member_2_thickness_mm=member_numbers["member_2_thickness_mm"],
                member_2_ultimate_mpa=member_numbers["member_2_ultimate_mpa"],
                member_2_modulus_mpa=member_numbers["member_2_modulus_mpa"],
                raw_flag=raw_flag,
            )
        )

    force_count_line, force_count_text = cursor.next_line("force_count")
    force_count_tokens = _tokens(force_count_text)
    _require_token_count(force_count_tokens, 1, line=force_count_line, field="force_count")
    force_count = _parse_integer_token(
        force_count_tokens[0],
        line=force_count_line,
        field="force_count",
    )
    if cursor.remaining() < force_count + 1:
        raise _parse_error(
            "MISSING_LINE",
            force_count_line,
            "force_count",
            "file ends before the force records and free moment.",
        )

    forces: list[LegacyNytForceRecord] = []
    for index in range(1, force_count + 1):
        force_line, force_text = cursor.next_line("force")
        force_tokens = _tokens(force_text)
        _require_token_count(force_tokens, len(_FORCE_FIELDS), line=force_line, field="force")
        values = {
            field: _parse_number_token(token, line=force_line, field=field)
            for field, token in zip(_FORCE_FIELDS, force_tokens, strict=True)
        }
        if values["magnitude_n"] < 0.0:
            raise _parse_error(
                "NEGATIVE_FORCE_MAGNITUDE",
                force_line,
                "magnitude_n",
                "magnitude_n must be greater than or equal to zero.",
            )
        forces.append(
            LegacyNytForceRecord(
                load_id=_generated_id("L", index),
                magnitude_n=values["magnitude_n"],
                application_x_mm=values["application_x_mm"],
                application_y_mm=values["application_y_mm"],
                angle_deg=values["angle_deg"],
            )
        )

    moment_line, moment_text = cursor.next_line("free_moment_n_mm")
    moment_tokens = _tokens(moment_text)
    _require_token_count(moment_tokens, 1, line=moment_line, field="free_moment_n_mm")
    free_moment_n_mm = _parse_number_token(
        moment_tokens[0],
        line=moment_line,
        field="free_moment_n_mm",
    )
    extra = cursor.extra_nonblank()
    if extra is not None:
        extra_line, _extra_text = extra
        raise LegacyNytParseError(
            "EXTRA_LINE",
            f"line {extra_line}, field trailing_content: extra nonblank line.",
            line=extra_line,
            field="trailing_content",
        )

    return LegacyNytSnapshot(
        format_id=LEGACY_NYT_FORMAT_ID,
        mapping_revision=LEGACY_NYT_MAPPING_REVISION,
        encoding=encoding,
        title=title,
        fasteners=tuple(fasteners),
        forces=tuple(forces),
        free_moment_n_mm=free_moment_n_mm,
    )


def _require_nyt_suffix(path: Path) -> None:
    if path.suffix.lower() != _NYT_SUFFIX:
        raise LegacyNytSuffixError(
            "INVALID_SOURCE_SUFFIX",
            "legacy path loaders accept only the .nyt suffix.",
        )


def load_legacy_nyt_snapshot(path: Path, *, encoding: str = "cp1250") -> LegacyNytSnapshot:
    """Read bytes from ``path`` and parse a snapshot. The path is not stored."""

    _require_nyt_suffix(path)
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise LegacyNytError(
            "UNREADABLE_FILE",
            "Cannot read source file.",
        ) from exc
    return parse_legacy_nyt_bytes(data, encoding=encoding)


def _imported_quantity(
    value: float,
    unit: str,
    source: str,
    warnings: tuple[str, ...] = (),
) -> Quantity:
    return Quantity(
        value=value,
        unit=unit,
        provenance=Provenance.IMPORTED_LEGACY,
        confidence=1.0,
        source=source,
        warnings=warnings,
    )


def _warning(
    code: str,
    field: str | None = None,
    record_id: str | None = None,
) -> LegacyNytImportMessage:
    return LegacyNytImportMessage(code=code, severity="warning", field=field, record_id=record_id)


def convert_legacy_nyt(
    snapshot: LegacyNytSnapshot,
    *,
    project_id: str,
    project_name: str | None = None,
) -> LegacyNytImportResult:
    """Build a solve-ready R0 project from an already parsed snapshot."""

    if not isinstance(snapshot, LegacyNytSnapshot):
        raise LegacyNytConversionError(
            "INVALID_SNAPSHOT_TYPE",
            "snapshot must be a LegacyNytSnapshot.",
        )
    if (
        not isinstance(project_id, str)
        or project_id.strip() == ""
        or project_id != project_id.strip()
    ):
        raise LegacyNytConversionError(
            "EMPTY_PROJECT_ID",
            "project_id must be a non-empty string without edge whitespace.",
        )
    if project_name is not None:
        if (
            not isinstance(project_name, str)
            or project_name.strip() == ""
            or project_name != project_name.strip()
        ):
            raise LegacyNytConversionError(
                "EMPTY_PROJECT_NAME",
                "project_name must be omitted or a non-empty string without edge whitespace.",
            )
        name = project_name
    elif snapshot.title == "":
        raise LegacyNytConversionError(
            "EMPTY_PROJECT_NAME",
            "A blank legacy title requires an explicit project name.",
        )
    else:
        name = snapshot.title

    messages: list[LegacyNytImportMessage] = [
        _warning("LIMITED_LEGACY_COMPATIBILITY"),
        _warning("LEGACY_VALUES_NOT_ALLOWABLES"),
    ]
    seen_flags: set[str] = set()
    for fastener in snapshot.fasteners:
        if fastener.raw_flag not in seen_flags:
            seen_flags.add(fastener.raw_flag)
            messages.append(
                _warning(
                    "UNINTERPRETED_LEGACY_FLAG",
                    field="raw_flag",
                    record_id=fastener.fastener_id,
                )
            )
        for field in _PRESERVED_WARNING_FIELDS:
            value = getattr(fastener, field)
            if value <= 0.0:
                messages.append(
                    _warning(
                        "LEGACY_NONPOSITIVE_PRESERVED_VALUE",
                        field=field,
                        record_id=fastener.fastener_id,
                    )
                )

    fasteners = tuple(
        RigidPlanarFastenerDefinition(
            fastener_id=item.fastener_id,
            x=_imported_quantity(item.x_mm, "mm", "legacy_nyt:x"),
            y=_imported_quantity(item.y_mm, "mm", "legacy_nyt:y"),
            relative_weight=_imported_quantity(
                item.shear_plane_count * item.diameter_mm**2,
                "dimensionless",
                "legacy_nyt:relative_weight",
                ("LEGACY_WEIGHT_N_D2_NOT_STIFFNESS",),
            ),
        )
        for item in snapshot.fasteners
    )
    forces = tuple(
        PlanarForceDefinition(
            load_id=item.load_id,
            fx=_imported_quantity(
                item.magnitude_n * math.cos(math.radians(item.angle_deg)),
                "N",
                "legacy_nyt:force_magnitude",
            ),
            fy=_imported_quantity(
                item.magnitude_n * math.sin(math.radians(item.angle_deg)),
                "N",
                "legacy_nyt:force_magnitude",
            ),
            x=_imported_quantity(item.application_x_mm, "mm", "legacy_nyt:application_x"),
            y=_imported_quantity(item.application_y_mm, "mm", "legacy_nyt:application_y"),
        )
        for item in snapshot.forces
    )
    free_moments = (
        FreeMomentDefinition(
            load_id="M001",
            mz=_imported_quantity(snapshot.free_moment_n_mm, "N*mm", "legacy_nyt:free_moment"),
        ),
    )
    document = ProjectDocument(
        project=Project(
            project_id=project_id,
            name=name,
            part_designation=None,
            drawing_number=None,
            revision=None,
            notes=None,
            unit_system=UnitSystem.SI,
        ),
        input_revision=0,
        analysis_settings=AnalysisSettings(
            method_id=LEGACY_R0_METHOD_ID,
            method_revision=LEGACY_R0_METHOD_REVISION,
        ),
        analysis_input=RigidPlanarDefinition(
            fasteners=fasteners,
            forces=forces,
            free_moments=free_moments,
        ),
        legacy_import=snapshot,
    )
    report = LegacyNytImportReport(
        encoding=snapshot.encoding,
        fastener_count=len(snapshot.fasteners),
        force_count=len(snapshot.forces),
        method_id=LEGACY_R0_METHOD_ID,
        method_revision=LEGACY_R0_METHOD_REVISION,
        messages=tuple(messages),
    )
    return LegacyNytImportResult(document=document, report=report)


def import_legacy_nyt(
    path: Path,
    *,
    project_id: str,
    project_name: str | None = None,
    encoding: str = "cp1250",
) -> LegacyNytImportResult:
    """Load a ``.nyt`` path and convert it. The source path is never stored."""

    snapshot = load_legacy_nyt_snapshot(path, encoding=encoding)
    return convert_legacy_nyt(snapshot, project_id=project_id, project_name=project_name)
