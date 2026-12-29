"""Fail-closed privacy scrub for the intended tracked tree.

The denylist of sensitive names lives outside the repository as SHA-256
hashes of NFKC/casefolded tokens. This script never writes a denylist.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

DENYLIST_ALGORITHM = "sha256-nfkc-casefold"
DENYLIST_ENV = "JOINTBUTION_SCRUB_DENYLIST"

SKIP_DIR_NAMES = {
    ".git",
    ".venv",
    ".mypy_cache",
    ".ruff_cache",
    ".pytest_cache",
    "__pycache__",
    "dist",
    "build",
    ".eggs",
    ".tmp",
}
SKIP_DIR_PREFIXES = (
    ".pytest_basetemp",
    ".pytest_tmp",
    ".harness_tmp_",
    ".harness_pytest_",
)
SKIP_DIR_SUFFIXES = (".egg-info",)

TEXT_EXTENSIONS = {
    ".bat",
    ".cfg",
    ".csv",
    ".css",
    ".html",
    ".in",
    ".ini",
    ".joint",
    ".json",
    ".md",
    ".nyt",
    ".nytx",
    ".out",
    ".ps1",
    ".py",
    ".pyi",
    ".qss",
    ".rhai",
    ".rst",
    ".svg",
    ".toml",
    ".txt",
    ".xml",
    ".yaml",
    ".yml",
}
TEXT_FILENAMES = {
    ".gitattributes",
    ".gitignore",
    "dockerfile",
    "license",
    "py.typed",
}
BINARY_EXTENSIONS = {
    ".bmp",
    ".dll",
    ".exe",
    ".gif",
    ".ico",
    ".jpeg",
    ".jpg",
    ".msi",
    ".pdf",
    ".png",
    ".pyd",
    ".so",
    ".whl",
    ".zip",
}
PROTECTED_ARTIFACT_EXTENSIONS = {".bmp", ".joint", ".nyt", ".nytx", ".out"}
SYNTHETIC_FIXTURE_DIR = Path("tests") / "fixtures" / "synthetic"
# Written by tools/build_examples.py; a test compares them with the generator.
EXAMPLES_DIR = Path("src") / "jointbution" / "examples"
# Lists the reviewed images and manuals: path, SHA-256, source and license.
LISTED_BINARY_EXTENSIONS = {".ico", ".pdf", ".png"}
BINARY_MANIFEST = Path("assets") / "manifest.json"

def _windows_abs_path_regex() -> re.Pattern[str]:
    """Build the path pattern at runtime so this file is not a self-hit.

    Drive letters must not match URL schemes such as ``https://``.
    """

    backslash = chr(92)
    drive = r"(?<![A-Za-z0-9])[A-Za-z]:"
    drive_path = (
        drive
        + "(?:"
        + re.escape(backslash)
        + "|"
        + re.escape("/")
        + "(?!/))"
        + r"[^\s\"'<>]+"
    )
    unc = (
        re.escape(backslash * 2)
        + r"[^\s"
        + re.escape(backslash)
        + r"/]+"
        + re.escape(backslash)
        + r"[^\s\"'<>]+"
    )
    return re.compile(drive_path + "|" + unc)


WINDOWS_ABS_PATH = _windows_abs_path_regex()
EMAIL = re.compile(
    r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b",
)
# Runs of digits and runs of letters, accented ones included.
WORD = re.compile(r"\d+|[^\W\d_]+")
# Characters that may stand between the words of one listed name.
NAME_SEPARATORS = frozenset(" \t._-@")
MAX_NAME_WORDS = 8
# License texts of the shipped libraries must keep the addresses of their
# authors. Only this file, only addresses; names and paths are still checked.
LICENSE_TEXTS = Path("THIRD_PARTY_LICENSES.txt")
# Methods and data that belong only to an internal version, never to this one.
# Written in two parts so that this file is not a self-hit.
INTERNAL_ONLY = re.compile("company" + r"[\s_-]?" + "rivet", re.IGNORECASE)
PATH_LIKE = re.compile(r"[^\s\"'<>()[\]]*[\\/][^\s\"'<>()[\]]*")
PROTECTED_SUFFIXES = (".joint", ".nyt", ".nytx")


class ScrubConfigError(Exception):
    """Denylist or scan root cannot be used; fail closed."""


@dataclass(frozen=True, slots=True)
class Finding:
    kind: str
    relative_path: str
    line: int | None
    detail: str


@dataclass(frozen=True, slots=True)
class Denylist:
    """Private hashes separated by match semantics."""

    token_hashes: frozenset[str]
    path_segment_hashes: frozenset[str]


def hash_token(token: str) -> str:
    normalized = unicodedata.normalize("NFKC", token).strip().casefold()
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def _word_spans(text: str) -> list[tuple[int, int]]:
    """Start and end of every word. A capital after a small letter starts one."""

    spans: list[tuple[int, int]] = []
    for match in WORD.finditer(text):
        start = match.start()
        for index in range(match.start() + 1, match.end()):
            if text[index].isupper() and text[index - 1].islower():
                spans.append((start, index))
                start = index
        spans.append((start, match.end()))
    return spans


def name_candidates(text: str) -> set[str]:
    """Every name of up to ``MAX_NAME_WORDS`` words that ``text`` could contain.

    A hash has no substrings, so each run of neighbouring words is a candidate
    with its own separators. A listed name is then found at the end of a
    sentence, inside a longer file name, with accents and in several words.
    An inflected form is another name and must be listed separately.
    """

    normalized = unicodedata.normalize("NFKC", text)
    spans = _word_spans(normalized)
    candidates: set[str] = set()
    for first, (start, _) in enumerate(spans):
        for last in range(first, min(first + MAX_NAME_WORDS, len(spans))):
            if last > first:
                gap = normalized[spans[last - 1][1] : spans[last][0]]
                if not set(gap) <= NAME_SEPARATORS:
                    break
            candidates.add(" ".join(normalized[start : spans[last][1]].split()))
    return candidates


def _contains_listed_name(text: str, denylist: Denylist) -> bool:
    if not denylist.token_hashes:
        return False
    return any(hash_token(item) in denylist.token_hashes for item in name_candidates(text))


def load_denylist(path: Path) -> Denylist:
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ScrubConfigError(f"Cannot read denylist: {exc.strerror}.") from exc
    except UnicodeDecodeError as exc:
        raise ScrubConfigError("Denylist is not valid UTF-8.") from exc
    try:
        parsed: object = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ScrubConfigError(f"Denylist is not valid JSON: {exc.msg}.") from exc
    if not isinstance(parsed, dict):
        raise ScrubConfigError("Denylist root must be a JSON object.")
    algorithm = parsed.get("algorithm")
    if algorithm != DENYLIST_ALGORITHM:
        raise ScrubConfigError(
            f"Unsupported denylist algorithm {algorithm!r}; "
            f"expected {DENYLIST_ALGORITHM!r}.",
        )
    hashes = parsed.get("hashes")
    if not isinstance(hashes, list) or not all(isinstance(item, str) for item in hashes):
        raise ScrubConfigError("Denylist hashes must be an array of strings.")
    path_hashes = parsed.get("path_hashes")
    if not isinstance(path_hashes, list) or not all(
        isinstance(item, str) for item in path_hashes
    ):
        raise ScrubConfigError("Denylist path_hashes must be an array of strings.")
    return Denylist(
        token_hashes=frozenset(item.casefold() for item in hashes),
        path_segment_hashes=frozenset(item.casefold() for item in path_hashes),
    )


def _is_skipped_directory(name: str) -> bool:
    if name in SKIP_DIR_NAMES:
        return True
    if name.endswith(SKIP_DIR_SUFFIXES):
        return True
    return any(name.startswith(prefix) for prefix in SKIP_DIR_PREFIXES)


def _relative_to(root: Path, path: Path) -> Path:
    try:
        return path.relative_to(root)
    except ValueError:
        return Path(path.name)


def _is_synthetic_fixture(relative: Path) -> bool:
    # The examples folder is flat, so a file in a subfolder is not one of them.
    if relative.parent == EXAMPLES_DIR and relative.suffix.lower() == ".joint":
        return True
    parts = relative.parts
    return parts[: len(SYNTHETIC_FIXTURE_DIR.parts)] == SYNTHETIC_FIXTURE_DIR.parts


def _is_text_file(path: Path) -> bool:
    if path.suffix.lower() in TEXT_EXTENSIONS:
        return True
    return path.name.lower() in TEXT_FILENAMES


def _iter_files(root: Path) -> Iterable[Path]:
    for current, dirnames, filenames in os.walk(root):
        dirnames[:] = [name for name in dirnames if not _is_skipped_directory(name)]
        for filename in filenames:
            yield Path(current) / filename


def _add(
    findings: list[Finding],
    kind: str,
    relative: Path,
    line: int | None,
    detail: str,
) -> None:
    findings.append(
        Finding(
            kind=kind,
            relative_path=relative.as_posix(),
            line=line,
            detail=detail,
        )
    )


def _scan_text(
    relative: Path,
    text: str,
    denylist: Denylist,
    findings: list[Finding],
) -> None:
    for line_number, line in enumerate(text.splitlines(), start=1):
        for match in WINDOWS_ABS_PATH.finditer(line):
            matched = match.group(0)
            lowered = matched.casefold()
            if lowered.endswith(PROTECTED_SUFFIXES):
                _add(
                    findings,
                    "PROTECTED_SOURCE",
                    relative,
                    line_number,
                    "Absolute path reference to a local project source file.",
                )
            else:
                _add(
                    findings,
                    "WINDOWS_PATH",
                    relative,
                    line_number,
                    "Windows absolute path.",
                )
        for _match in EMAIL.finditer(line):
            if relative == LICENSE_TEXTS:
                continue
            _add(
                findings,
                "EMAIL",
                relative,
                line_number,
                "Email address.",
            )
        if _contains_listed_name(line, denylist):
            _add(
                findings,
                "PROTECTED_SOURCE",
                relative,
                line_number,
                "Token matches the external hashed denylist.",
            )
        if denylist.path_segment_hashes:
            for path_reference in PATH_LIKE.findall(line):
                for segment in re.split(r"[\\/]", path_reference):
                    cleaned_segment = segment.strip(" .,:;`*{}")
                    if (
                        cleaned_segment
                        and hash_token(cleaned_segment) in denylist.path_segment_hashes
                    ):
                        _add(
                            findings,
                            "PROTECTED_SOURCE",
                            relative,
                            line_number,
                            "Path references a protected local source directory.",
                        )
                        break


def _scan_file_name(relative: Path, denylist: Denylist, findings: list[Finding]) -> None:
    if _contains_listed_name(relative.as_posix(), denylist):
        _add(
            findings,
            "PROTECTED_SOURCE",
            relative,
            None,
            "File name matches the external hashed denylist.",
        )
    if any(hash_token(segment) in denylist.path_segment_hashes for segment in relative.parts):
        _add(
            findings,
            "PROTECTED_SOURCE",
            relative,
            None,
            "File path contains a protected source directory.",
        )


def scan_internal_only(root: Path) -> list[Finding]:
    """One finding per file that still carries the internal rivet method.

    A public version must not contain it. Git history is not read here, so a
    public version also has to start from a repository without this history.
    """

    findings: list[Finding] = []
    resolved_root = root.resolve()
    for path in _iter_files(resolved_root):
        relative = _relative_to(resolved_root, path)
        content = path.read_bytes().decode("utf-8", errors="replace")
        if INTERNAL_ONLY.search(content) or INTERNAL_ONLY.search(relative.as_posix()):
            _add(findings, "INTERNAL_ONLY", relative, None, "Internal rivet method or data.")
    findings.sort(key=lambda item: item.relative_path)
    return findings


def _is_listed_image(root: Path, relative: Path) -> bool:
    """True for an image whose path and bytes match its manifest record.

    A person looks at an image or a manual before it is listed, because the scan cannot
    read text inside it. A changed file has another SHA-256 and is refused again.
    """

    if relative.suffix.lower() not in LISTED_BINARY_EXTENSIONS:
        return False
    try:
        manifest = json.loads((root / BINARY_MANIFEST).read_text(encoding="utf-8"))
        record = manifest[relative.as_posix()]
        listed_hash = record["sha256"]
        described = bool(record["source"]) and bool(record["license"])
        actual_hash = hashlib.sha256((root / relative).read_bytes()).hexdigest()
    except (OSError, ValueError, KeyError, TypeError):
        return False
    return described and listed_hash == actual_hash


def scan_tree(root: Path, denylist_path: Path | None = None) -> list[Finding]:
    """Scan ``root`` and return findings. Raises if configuration is unusable."""

    if not root.exists() or not root.is_dir():
        raise ScrubConfigError("Scan root must be an existing directory.")
    resolved_root = root.resolve()
    denylist = Denylist(token_hashes=frozenset(), path_segment_hashes=frozenset())
    if denylist_path is not None:
        denylist = load_denylist(denylist_path)

    findings: list[Finding] = []
    for path in _iter_files(resolved_root):
        relative = _relative_to(resolved_root, path)
        suffix = path.suffix.lower()
        # The name of every file is checked, also of one that is not read below.
        _scan_file_name(relative, denylist, findings)
        if suffix in PROTECTED_ARTIFACT_EXTENSIONS and not _is_synthetic_fixture(relative):
            _add(
                findings,
                "PROTECTED_SOURCE",
                relative,
                None,
                "Non-synthetic project artifact is not allowed in the tree.",
            )
            continue
        if suffix in BINARY_EXTENSIONS:
            if _is_listed_image(resolved_root, relative):
                continue
            _add(
                findings,
                "BINARY",
                relative,
                None,
                "Unexpected binary file.",
            )
            continue
        if not _is_text_file(path):
            try:
                sample = path.read_bytes()[:8192]
            except OSError:
                _add(findings, "UNREADABLE", relative, None, "Could not read file.")
                continue
            if b"\x00" in sample:
                _add(findings, "BINARY", relative, None, "Unexpected binary file.")
                continue
            try:
                text = path.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                _add(
                    findings,
                    "UNREADABLE",
                    relative,
                    None,
                    "Non-text file without a known text extension.",
                )
                continue
            _scan_text(relative, text, denylist, findings)
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            _add(findings, "UNREADABLE", relative, None, "Text file is not valid UTF-8.")
            continue
        except OSError:
            _add(findings, "UNREADABLE", relative, None, "Could not read text file.")
            continue
        _scan_text(relative, text, denylist, findings)
    findings.sort(key=lambda item: (item.relative_path, item.line or 0, item.kind))
    return findings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Fail-closed privacy scrub of the intended tracked tree.",
    )
    parser.add_argument("root", nargs="?", default=".", help="Directory to scan.")
    parser.add_argument(
        "--denylist",
        default=None,
        help=(
            "JSON denylist of hashed tokens stored outside the repository. "
            f"Defaults to {DENYLIST_ENV} when set."
        ),
    )
    parser.add_argument(
        "--public-release",
        action="store_true",
        help="Also fail while the internal-only rivet method or data is present.",
    )
    args = parser.parse_args(argv)
    denylist_arg = args.denylist or os.environ.get(DENYLIST_ENV)
    if not denylist_arg:
        print(
            (
                "CONFIG: A private hashed denylist is required. Set "
                f"{DENYLIST_ENV} or pass --denylist."
            ),
            file=sys.stderr,
        )
        return 2
    denylist_path = Path(denylist_arg) if denylist_arg else None
    try:
        findings = scan_tree(Path(args.root), denylist_path=denylist_path)
        if args.public_release:
            findings.extend(scan_internal_only(Path(args.root)))
    except ScrubConfigError as exc:
        print(f"CONFIG: {exc}", file=sys.stderr)
        return 2
    for finding in findings:
        line = "-" if finding.line is None else str(finding.line)
        print(f"{finding.kind}: {finding.relative_path}:{line}: {finding.detail}")
    if findings:
        print(f"FAILED: {len(findings)} finding(s).", file=sys.stderr)
        return 1
    print("OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
