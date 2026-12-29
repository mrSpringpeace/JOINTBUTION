"""Build a room-temperature allowable library from a handbook transcription CSV.

The CSV contract, room-temperature window, bearing limitation and property
map are shared. A ``HandbookProfile`` supplies the library identity, the
handbook title and revision, the public URL and the source limitations.

MIL-HDBK-5J, *Metallic Materials and Elements for Aerospace Vehicle
Structures*, 31 January 2003, is cancelled and superseded by MMPDS.
Distribution statement A: approved for public release; distribution is
unlimited. Profile ``mil-hdbk-5j`` rebuilds that public library.

Profile ``mmpds-03`` is the licensed MMPDS-03 handbook of 1 October 2006.
It has no public URL and no default paths. The command refuses a resolved
path inside this repository so a licensed transcription cannot be written
into the tracked tree by accident. The command prints no local path.

This tool does not evaluate a strength equation. It transcribes one CSV
row into one claim per product form and direction.

The bearing limitation is the MIL-HDBK-5J §1.4.7.1 sentence, reused by the
shared transcription contract. It is not a separately transcribed MMPDS
paragraph. §1.4.7.1 tabulates bearing yield stress (Fbry) and bearing
ultimate stress (Fbru) for edge margins e/D = 1.5 and 2.0. Bearing values
for e/D of 1.5 are not intended for designs of e/D < 1.5. Bearing design
properties apply to t/D 0.25-0.50. Bearing values are dry-pin values.

Owner decision of 2026-10-26: the transcribed tables are room-temperature
values. No temperature curve is applied. Every claim is limited to
288.15 K-303.15 K (15 °C-30 °C). Confidence 1.0 means the magnitude is the
transcribed table value, not that the handbook edition is current.
"""

from __future__ import annotations

import argparse
import csv
import math
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from io import StringIO
from pathlib import Path

from jointbution.core import (
    AllowableApplicability,
    AllowableBasis,
    AllowableDefinition,
    AllowableProperty,
    AssessmentSource,
    MaterialFamily,
    Provenance,
    Quantity,
    QuantityRange,
    StatisticalBasis,
)
from jointbution.core.errors import InvalidAssessmentError, InvalidQuantityError
from jointbution.io import dumps_allowable_library

_REPO_ROOT = Path(__file__).resolve().parents[1]

# MIL-HDBK-5J §1.4.7.1. The numbers are those handbook limits, not a fit.
# The shared CSV contract reuses this sentence on every profile's bearing
# claims. It is not a separately transcribed MMPDS paragraph.
_BEARING_LIMITATION = (
    "dry-pin bearing value; valid for t/D 0.25-0.50; e/D below 1.5 not covered"
)
# Owner decision 2026-10-26. The handbook tables are room-temperature
# values. No temperature curve is applied. Shared by every profile.
_ROOM_TEMPERATURE_MIN_K = 288.15
_ROOM_TEMPERATURE_MAX_K = 303.15

_HEADER = (
    "value_id",
    "table",
    "pdf_page",
    "printed_page",
    "source_column",
    "property",
    "statistical_basis",
    "value",
    "unit",
    "material_family",
    "designation",
    "product_forms",
    "condition",
    "directions",
    "thickness_min",
    "thickness_max",
    "thickness_unit",
    "edge_distance_ratio",
    "note",
)
_OPTIONAL_COLUMNS = frozenset({"edge_distance_ratio", "note"})
_BEARING_PROPERTIES = frozenset({AllowableProperty.FBRU, AllowableProperty.FBRY})
_PROPERTY_BY_NAME = {
    "Ftu": (AllowableProperty.FTU, AllowableBasis.ULTIMATE),
    "Fty": (AllowableProperty.FTY, AllowableBasis.YIELD),
    "Fcy": (AllowableProperty.FCY, AllowableBasis.YIELD),
    "Fsu": (AllowableProperty.FSU, AllowableBasis.ULTIMATE),
    "Fbru": (AllowableProperty.FBRU, AllowableBasis.ULTIMATE),
    "Fbry": (AllowableProperty.FBRY, AllowableBasis.YIELD),
}
_STATISTICAL_BY_NAME = {
    "a_basis": StatisticalBasis.A_BASIS,
    "b_basis": StatisticalBasis.B_BASIS,
    "s_basis": StatisticalBasis.S_BASIS,
}

# Printed when a licensed profile is pointed at the repository. The text
# names the rule. It must not contain a path.
LICENSED_REPOSITORY_PATH_RULE = (
    "A licensed handbook CSV or library must stay outside the repository."
)

_MIL_TITLE = "MIL-HDBK-5J Metallic Materials and Elements for Aerospace Vehicle Structures"
_MIL_LIMITATIONS = (
    "Cancelled handbook superseded by MMPDS; values are not current MMPDS allowables.",
    "Room temperature only.",
)
_MMPDS_TITLE = "MMPDS-03 Metallic Materials Properties Development and Standardization"
_MMPDS_LIMITATIONS = (
    "Licensed handbook (copyright FAA, licensed to Battelle); values must not be redistributed.",
    "Room temperature only.",
    "MMPDS-03 is not the current MMPDS edition.",
)


class HandbookLibraryError(ValueError):
    """One transcribed row, or the CSV header, cannot become a claim."""

    def __init__(self, value_id: str, message: str) -> None:
        self.value_id = value_id
        prefix = f"{value_id}: " if value_id else ""
        super().__init__(prefix + message)


@dataclass(frozen=True, slots=True)
class HandbookProfile:
    """Identity and path policy for one handbook transcription.

    ``licensed`` profiles have no default paths. The command then requires
    ``--csv`` and ``--library`` and refuses either path when it resolves
    inside the repository root.
    """

    profile_id: str
    library_id: str
    library_revision: str
    handbook_title: str
    handbook_revision: str
    public_url: str | None
    source_limitations: tuple[str, ...]
    licensed: bool
    default_csv: Path | None
    default_library: Path | None

    def __post_init__(self) -> None:
        if self.profile_id == "" or self.profile_id != self.profile_id.strip():
            raise HandbookLibraryError("", "profile_id is blank or padded.")
        csv_missing = self.default_csv is None
        library_missing = self.default_library is None
        if csv_missing != library_missing:
            raise HandbookLibraryError(
                "",
                "default CSV and library paths must both be set or both be absent.",
            )
        if self.licensed and not csv_missing:
            raise HandbookLibraryError(
                "",
                "a licensed profile must not carry default paths.",
            )


MIL_HDBK_5J_PROFILE = HandbookProfile(
    profile_id="mil-hdbk-5j",
    library_id="mil-hdbk-5j-rt",
    library_revision="MIL-HDBK-5J 2003-01-31; transcription 1",
    handbook_title=_MIL_TITLE,
    handbook_revision="J (31 January 2003)",
    public_url="https://everyspec.com/MIL-HDBK/MIL-HDBK-0001-0099/MIL_HDBK_5J_139/",
    source_limitations=_MIL_LIMITATIONS,
    licensed=False,
    default_csv=_REPO_ROOT / "libraries" / "sources" / "mil_hdbk_5j_rt.csv",
    default_library=_REPO_ROOT / "libraries" / "mil_hdbk_5j_rt.json",
)
MMPDS_03_PROFILE = HandbookProfile(
    profile_id="mmpds-03",
    library_id="mmpds-03-rt",
    library_revision="MMPDS-03 2006-10-01; transcription 1",
    handbook_title=_MMPDS_TITLE,
    handbook_revision="MMPDS-03 (1 October 2006)",
    public_url=None,
    source_limitations=_MMPDS_LIMITATIONS,
    licensed=True,
    default_csv=None,
    default_library=None,
)
PROFILES: Mapping[str, HandbookProfile] = {
    MIL_HDBK_5J_PROFILE.profile_id: MIL_HDBK_5J_PROFILE,
    MMPDS_03_PROFILE.profile_id: MMPDS_03_PROFILE,
}


@dataclass(frozen=True, slots=True)
class _SourceRow:
    """One CSV value before it expands across form and direction."""

    value_id: str
    table: str
    pdf_page: str
    printed_page: str
    source_column: str
    property_name: AllowableProperty
    basis: AllowableBasis
    statistical_basis: StatisticalBasis
    value: float
    unit: str
    material_family: MaterialFamily
    designation: str
    product_forms: tuple[str, ...]
    condition: str
    directions: tuple[str, ...]
    thickness_min: float
    thickness_max: float
    thickness_unit: str
    edge_distance_ratio: float | None
    note: str | None


def _require_text(token: str, value_id: str, field: str) -> str:
    if token == "" or token != token.strip():
        raise HandbookLibraryError(
            value_id,
            f"{field} is blank or has surrounding whitespace.",
        )
    return token


def _parse_float(token: str, value_id: str, field: str) -> float:
    if token == "" or token != token.strip():
        raise HandbookLibraryError(
            value_id,
            f"{field} is blank or has surrounding whitespace.",
        )
    try:
        number = float(token)
    except ValueError as exc:
        raise HandbookLibraryError(value_id, f"{field} is not a float.") from exc
    if not math.isfinite(number):
        raise HandbookLibraryError(value_id, f"{field} is not finite.")
    return number


def _split_tokens(token: str, value_id: str, field: str) -> tuple[str, ...]:
    text = _require_text(token, value_id, field)
    parts = tuple(text.split("|"))
    if any(part == "" or part != part.strip() for part in parts):
        raise HandbookLibraryError(value_id, f"{field} contains a blank token.")
    if len(set(parts)) != len(parts):
        raise HandbookLibraryError(value_id, f"{field} repeats a token.")
    return parts


def _table_id(table: str) -> str:
    """Handbook table number. ``Table 3.2.3.0(b1)`` becomes ``3.2.3.0(b1)``."""

    prefix = "Table "
    if table.startswith(prefix):
        return table[len(prefix) :]
    return table


def _handbook_stem(title: str) -> str:
    """Short handbook name used as the ``source_id`` prefix.

    The public library already stores ``MIL-HDBK-5J-<table>``. That stem
    is the first token of the handbook title. The same rule stores
    ``MMPDS-03-<table>`` for the licensed profile, so the two handbooks
    do not share a source identity.
    """

    stem = title.split(" ", 1)[0]
    if stem == "" or stem != stem.strip():
        raise HandbookLibraryError("", "handbook_title has no source-id stem.")
    return stem


def _parse_row(cells: Sequence[str], line_number: int) -> _SourceRow:
    if len(cells) != len(_HEADER):
        value_id = cells[0].strip() if cells else ""
        raise HandbookLibraryError(
            value_id,
            f"line {line_number} has {len(cells)} columns; expected {len(_HEADER)}.",
        )
    raw = dict(zip(_HEADER, cells, strict=True))
    value_id = raw["value_id"].strip()
    if value_id == "" or raw["value_id"] != value_id:
        raise HandbookLibraryError(
            "",
            f"line {line_number} has a blank or padded value_id.",
        )
    for column in _HEADER:
        if column in _OPTIONAL_COLUMNS:
            continue
        _require_text(raw[column], value_id, column)

    property_pair = _PROPERTY_BY_NAME.get(raw["property"])
    if property_pair is None:
        raise HandbookLibraryError(
            value_id,
            f"property {raw['property']!r} is not a transcribed material stress.",
        )
    property_name, basis = property_pair
    statistical_basis = _STATISTICAL_BY_NAME.get(raw["statistical_basis"])
    if statistical_basis is None:
        raise HandbookLibraryError(
            value_id,
            f"statistical_basis {raw['statistical_basis']!r} is not a_basis, b_basis or s_basis.",
        )
    try:
        material_family = MaterialFamily(raw["material_family"])
    except ValueError as exc:
        raise HandbookLibraryError(
            value_id,
            f"material_family {raw['material_family']!r} is not a MaterialFamily.",
        ) from exc

    thickness_min = _parse_float(raw["thickness_min"], value_id, "thickness_min")
    thickness_max = _parse_float(raw["thickness_max"], value_id, "thickness_max")
    if thickness_min > thickness_max:
        raise HandbookLibraryError(
            value_id,
            "thickness_min is greater than thickness_max.",
        )
    edge_token = raw["edge_distance_ratio"]
    if edge_token == "":
        edge_distance_ratio = None
    else:
        edge_distance_ratio = _parse_float(edge_token, value_id, "edge_distance_ratio")
    note_token = raw["note"]
    if note_token == "":
        note = None
    else:
        note = _require_text(note_token, value_id, "note")

    return _SourceRow(
        value_id=value_id,
        table=_require_text(raw["table"], value_id, "table"),
        pdf_page=_require_text(raw["pdf_page"], value_id, "pdf_page"),
        printed_page=_require_text(raw["printed_page"], value_id, "printed_page"),
        source_column=_require_text(raw["source_column"], value_id, "source_column"),
        property_name=property_name,
        basis=basis,
        statistical_basis=statistical_basis,
        value=_parse_float(raw["value"], value_id, "value"),
        unit=_require_text(raw["unit"], value_id, "unit"),
        material_family=material_family,
        designation=_require_text(raw["designation"], value_id, "designation"),
        product_forms=_split_tokens(raw["product_forms"], value_id, "product_forms"),
        condition=_require_text(raw["condition"], value_id, "condition"),
        directions=_split_tokens(raw["directions"], value_id, "directions"),
        thickness_min=thickness_min,
        thickness_max=thickness_max,
        thickness_unit=_require_text(raw["thickness_unit"], value_id, "thickness_unit"),
        edge_distance_ratio=edge_distance_ratio,
        note=note,
    )


def _parse_csv(csv_text: str) -> tuple[_SourceRow, ...]:
    if csv_text.startswith("\ufeff"):
        raise HandbookLibraryError("", "CSV starts with a UTF-8 BOM.")
    rows = list(csv.reader(StringIO(csv_text, newline="")))
    if not rows:
        raise HandbookLibraryError("", "CSV is empty.")
    if tuple(rows[0]) != _HEADER:
        raise HandbookLibraryError("", "CSV header does not match the transcription contract.")
    parsed: list[_SourceRow] = []
    seen_value_ids: set[str] = set()
    for line_number, cells in enumerate(rows[1:], start=2):
        if cells == [] or all(cell == "" for cell in cells):
            raise HandbookLibraryError("", f"line {line_number} is blank.")
        row = _parse_row(cells, line_number)
        if row.value_id in seen_value_ids:
            raise HandbookLibraryError(row.value_id, "value_id is duplicated.")
        seen_value_ids.add(row.value_id)
        parsed.append(row)
    if not parsed:
        raise HandbookLibraryError("", "CSV has no data rows.")
    return tuple(parsed)


def _library_quantity(value: float, unit: str, source: str) -> Quantity:
    return Quantity(
        value=value,
        unit=unit,
        provenance=Provenance.LIBRARY,
        confidence=1.0,
        source=source,
        warnings=(),
    )


def _scope_for(rows: Sequence[_SourceRow]) -> str:
    """Name the product a table covers. Order follows the first transcribed row."""

    products: list[str] = []
    forms: list[str] = []
    for row in rows:
        product = f"{row.designation} {row.condition}"
        if product not in products:
            products.append(product)
        for form in row.product_forms:
            if form not in forms:
                forms.append(form)
    return f"{'; '.join(products)}; product forms: {', '.join(forms)}"


def _source_for(
    profile: HandbookProfile,
    row: _SourceRow,
    scope: str,
) -> AssessmentSource:
    # One source identity per handbook table. The locator still names the
    # column, because that is where the transcribed number is printed.
    locator = (
        f"{row.table}, PDF page {row.pdf_page} (printed {row.printed_page}), "
        f"column {row.source_column}"
    )
    return AssessmentSource(
        source_id=f"{_handbook_stem(profile.handbook_title)}-{_table_id(row.table)}",
        title=profile.handbook_title,
        revision=profile.handbook_revision,
        locator=locator,
        public_url=profile.public_url,
        scope=scope,
        limitations=profile.source_limitations,
    )


def _limitations_for(row: _SourceRow) -> tuple[str, ...]:
    items: list[str] = []
    if row.note is not None:
        items.append(row.note)
    if row.property_name in _BEARING_PROPERTIES:
        items.append(_BEARING_LIMITATION)
    if len(items) != len(set(items)):
        raise HandbookLibraryError(row.value_id, "limitations would contain a duplicate.")
    return tuple(items)


def _claim_for(
    row: _SourceRow,
    form: str,
    direction: str,
    source: AssessmentSource,
) -> AllowableDefinition:
    allowable_id = f"{row.value_id}-{form}-{direction}".replace(" ", "_")
    edge = (
        None
        if row.edge_distance_ratio is None
        else _library_quantity(row.edge_distance_ratio, "dimensionless", row.value_id)
    )
    try:
        return AllowableDefinition(
            allowable_id=allowable_id,
            property=row.property_name,
            basis=row.basis,
            value=_library_quantity(row.value, row.unit, row.value_id),
            applicability=AllowableApplicability(
                material_family=row.material_family,
                fastener_kind=None,
                material_designation=row.designation,
                product_form=form,
                condition=row.condition,
                direction=direction,
                thickness_range=QuantityRange(
                    minimum=_library_quantity(
                        row.thickness_min,
                        row.thickness_unit,
                        row.value_id,
                    ),
                    maximum=_library_quantity(
                        row.thickness_max,
                        row.thickness_unit,
                        row.value_id,
                    ),
                ),
                diameter_range=None,
                edge_distance_ratio=edge,
                temperature_range=QuantityRange(
                    minimum=_library_quantity(
                        _ROOM_TEMPERATURE_MIN_K,
                        "K",
                        row.value_id,
                    ),
                    maximum=_library_quantity(
                        _ROOM_TEMPERATURE_MAX_K,
                        "K",
                        row.value_id,
                    ),
                ),
                statistical_basis=row.statistical_basis,
                joint_configuration=None,
                limitations=_limitations_for(row),
            ),
            source=source,
        )
    except (InvalidAssessmentError, InvalidQuantityError) as exc:
        raise HandbookLibraryError(row.value_id, str(exc)) from exc


def build_handbook_allowables(
    csv_text: str,
    profile: HandbookProfile,
) -> tuple[AllowableDefinition, ...]:
    """Expand every transcribed value to one claim per form and direction."""

    rows = _parse_csv(csv_text)
    rows_by_table: dict[str, list[_SourceRow]] = {}
    for row in rows:
        rows_by_table.setdefault(row.table, []).append(row)
    scope_by_table = {
        table: _scope_for(table_rows) for table, table_rows in rows_by_table.items()
    }
    claims: list[AllowableDefinition] = []
    seen_ids: set[str] = set()
    for row in rows:
        source = _source_for(profile, row, scope_by_table[row.table])
        for form in row.product_forms:
            for direction in row.directions:
                claim = _claim_for(row, form, direction, source)
                if claim.allowable_id in seen_ids:
                    raise HandbookLibraryError(
                        row.value_id,
                        f"allowable_id {claim.allowable_id!r} is duplicated.",
                    )
                seen_ids.add(claim.allowable_id)
                claims.append(claim)
    return tuple(claims)


def library_text_from_csv(csv_text: str, profile: HandbookProfile) -> str:
    """Serialize the transcription with the public library envelope."""

    return dumps_allowable_library(
        profile.library_id,
        profile.library_revision,
        build_handbook_allowables(csv_text, profile),
    )


def _read_text(path: Path) -> str:
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        raise HandbookLibraryError("", "UNREADABLE") from None
    return text


def _normalize_newlines(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _path_is_inside_repository(path: Path) -> bool:
    """Return whether ``path`` resolves to the repository root or below it.

    ``resolve`` removes ``..``, so a lexical prefix of the raw string is
    not the rule. Case is folded because Windows treats paths that differ
    only by case as the same file. A gitignored directory inside the root
    is still inside the root.
    """

    resolved_key = path.resolve().as_posix().casefold().rstrip("/")
    root_key = _REPO_ROOT.resolve().as_posix().casefold().rstrip("/")
    return resolved_key == root_key or resolved_key.startswith(f"{root_key}/")


def execute_profile_command(
    profile: HandbookProfile,
    csv_path: Path,
    library_path: Path,
    *,
    check: bool,
    error_label: str,
) -> int:
    """Check or write one library file. Prints no path.

    ``error_label`` is the name shown with the value id. The MIL wrapper
    keeps its historical label.
    """

    try:
        rebuilt = library_text_from_csv(_read_text(csv_path), profile)
        if check:
            existing = _normalize_newlines(_read_text(library_path))
            if existing != _normalize_newlines(rebuilt):
                print("mismatch", file=sys.stderr)
                return 1
            return 0
        library_path.write_text(rebuilt, encoding="utf-8", newline="\n")
    except HandbookLibraryError as exc:
        ident = exc.value_id if exc.value_id else "-"
        print(f"{error_label} {ident}", file=sys.stderr)
        return 1
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="build_handbook_library",
        description="Rebuild a room-temperature handbook allowable library.",
    )
    parser.add_argument(
        "--profile",
        required=True,
        choices=tuple(PROFILES),
        help="Handbook profile.",
    )
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--check",
        action="store_true",
        help="Exit non-zero when the library file differs from a rebuild.",
    )
    mode.add_argument(
        "--write",
        action="store_true",
        help="Write the library JSON from the transcription CSV.",
    )
    parser.add_argument(
        "--csv",
        type=Path,
        default=None,
        help="Transcription CSV. Required when the profile has no default path.",
    )
    parser.add_argument(
        "--library",
        type=Path,
        default=None,
        help="Library JSON. Required when the profile has no default path.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """Check or write one profile. Paths are not printed."""

    parser = build_parser()
    arguments = parser.parse_args(argv)
    profile = PROFILES[arguments.profile]
    csv_path = arguments.csv if arguments.csv is not None else profile.default_csv
    library_path = (
        arguments.library if arguments.library is not None else profile.default_library
    )
    if csv_path is None:
        parser.error("--csv is required for a profile with no default CSV path")
    if library_path is None:
        parser.error("--library is required for a profile with no default library path")
    if profile.licensed and (
        _path_is_inside_repository(csv_path) or _path_is_inside_repository(library_path)
    ):
        print(LICENSED_REPOSITORY_PATH_RULE, file=sys.stderr)
        return 2
    return execute_profile_command(
        profile,
        csv_path,
        library_path,
        check=bool(arguments.check),
        error_label="HandbookLibraryError",
    )


if __name__ == "__main__":
    raise SystemExit(main())
