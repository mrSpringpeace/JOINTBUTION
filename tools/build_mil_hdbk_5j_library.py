"""Build the public MIL-HDBK-5J room-temperature allowable library.

MIL-HDBK-5J, *Metallic Materials and Elements for Aerospace Vehicle
Structures*, 31 January 2003, is cancelled and superseded by MMPDS.
Distribution statement A: approved for public release; distribution is
unlimited. Transcription, claim expansion and the library envelope live in
``tools/build_handbook_library.py`` under profile ``mil-hdbk-5j``. This
module keeps the original command and function names.

This tool does not evaluate a strength equation. It transcribes one CSV
row into one claim per product form and direction. The room-temperature
window, bearing limitation and source limitations are the shared handbook
contract documented on that module.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from jointbution.core import AllowableDefinition

# ``tools`` is not a package. Loading this file by path does not put the
# script directory on ``sys.path``, so the sibling builder would not import.
# The CLI already has that directory at ``sys.path[0]`` when this file is
# the program.
_TOOLS_DIR = str(Path(__file__).resolve().parent)
if _TOOLS_DIR not in sys.path:
    sys.path.insert(0, _TOOLS_DIR)

from build_handbook_library import (  # noqa: E402, I001
    MIL_HDBK_5J_PROFILE,
    HandbookLibraryError,
    build_handbook_allowables,
    execute_profile_command,
    library_text_from_csv as _library_text_for_profile,
)

# Existing callers, including the MIL transcription tests, catch this name.
MilHdbk5jLibraryError = HandbookLibraryError

_default_csv = MIL_HDBK_5J_PROFILE.default_csv
_default_library = MIL_HDBK_5J_PROFILE.default_library
if not isinstance(_default_csv, Path) or not isinstance(_default_library, Path):
    raise RuntimeError("MIL-HDBK-5J profile is missing its default paths.")
DEFAULT_CSV_PATH = _default_csv
DEFAULT_LIBRARY_PATH = _default_library
LIBRARY_ID = MIL_HDBK_5J_PROFILE.library_id
LIBRARY_REVISION = MIL_HDBK_5J_PROFILE.library_revision


def build_mil_hdbk_5j_allowables(csv_text: str) -> tuple[AllowableDefinition, ...]:
    """Expand every transcribed value to one claim per form and direction."""

    return build_handbook_allowables(csv_text, MIL_HDBK_5J_PROFILE)


def library_text_from_csv(csv_text: str) -> str:
    """Serialize the transcription with the public library envelope."""

    return _library_text_for_profile(csv_text, MIL_HDBK_5J_PROFILE)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="build_mil_hdbk_5j_library",
        description="Rebuild the public MIL-HDBK-5J room-temperature library.",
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
        help="Write libraries/mil_hdbk_5j_rt.json from the transcription CSV.",
    )
    parser.add_argument("--csv", type=Path, default=DEFAULT_CSV_PATH)
    parser.add_argument("--library", type=Path, default=DEFAULT_LIBRARY_PATH)
    return parser


def main(argv: list[str] | None = None) -> int:
    """Check or write the committed library. Paths are not printed."""

    arguments = build_parser().parse_args(argv)
    return execute_profile_command(
        MIL_HDBK_5J_PROFILE,
        arguments.csv,
        arguments.library,
        check=bool(arguments.check),
        error_label="MilHdbk5jLibraryError",
    )


if __name__ == "__main__":
    raise SystemExit(main())
