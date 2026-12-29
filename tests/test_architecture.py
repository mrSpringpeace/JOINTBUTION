"""Architectural boundaries for jointbution.core."""

from __future__ import annotations

import ast
import subprocess
import sys
from pathlib import Path

import jointbution
import jointbution.core

ROOT = Path(__file__).resolve().parents[1]
CORE_DIR = ROOT / "src" / "jointbution" / "core"
ORCHESTRATION_DIR = ROOT / "src" / "jointbution" / "orchestration"
IO_DIR = ROOT / "src" / "jointbution" / "io"
GUI_DIR = ROOT / "src" / "jointbution" / "gui"
CLI_FILE = ROOT / "src" / "jointbution" / "cli.py"

FORBIDDEN_ROOT_MODULES = {
    "asyncio",
    "ctypes",
    "datetime",
    "ftplib",
    "http",
    "importlib",
    "json",
    "os",
    "pathlib",
    "pickle",
    "PyQt5",
    "PyQt6",
    "PySide6",
    "qtpy",
    "requests",
    "runpy",
    "shutil",
    "socket",
    "ssl",
    "subprocess",
    "sys",
    "tempfile",
    "time",
    "urllib",
}
FORBIDDEN_JOINTBUTION_PACKAGES = {
    "cli",
    "gui",
    "io",
    "orchestration",
    "reporting",
}


def _imported_names(tree: ast.AST) -> list[str]:
    names: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if node.level == 0:
                names.append(module)
                if module:
                    names.extend(f"{module}.{alias.name}" for alias in node.names)
                else:
                    names.extend(alias.name for alias in node.names)
            else:
                names.append(("." * node.level) + module)
                names.extend(alias.name for alias in node.names)
    return names


def test_installed_package_is_the_workspace_src() -> None:
    package_file = Path(jointbution.__file__).resolve()
    expected = (ROOT / "src" / "jointbution" / "__init__.py").resolve()
    assert package_file == expected


def test_core_sources_do_not_import_forbidden_modules() -> None:
    violations: list[str] = []
    for path in sorted(CORE_DIR.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        relative = path.relative_to(ROOT).as_posix()
        for name in _imported_names(tree):
            root_name = name.lstrip(".").split(".")[0]
            if root_name in FORBIDDEN_ROOT_MODULES:
                violations.append(f"{relative} imports {name}")
            if name == "jointbution" or name.startswith("jointbution."):
                remainder = name[len("jointbution") :].lstrip(".")
                top = remainder.split(".", 1)[0]
                if top in FORBIDDEN_JOINTBUTION_PACKAGES:
                    violations.append(f"{relative} imports {name}")
            if name in FORBIDDEN_JOINTBUTION_PACKAGES:
                violations.append(f"{relative} imports {name}")
    assert violations == []


def test_importing_core_does_not_load_higher_layers() -> None:
    script = """
import sys
import jointbution.core
forbidden = [
    "jointbution.io",
    "jointbution.cli",
    "jointbution.gui",
    "jointbution.orchestration",
    "jointbution.reporting",
    "PySide6",
    "PyQt6",
    "PyQt5",
]
loaded = [name for name in forbidden if name in sys.modules]
if loaded:
    raise SystemExit("loaded forbidden modules: " + ",".join(loaded))
"""
    result = subprocess.run(
        [sys.executable, "-c", script],
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert result.returncode == 0, result.stderr or result.stdout


def test_orchestration_imports_only_core_and_standard_pure_modules() -> None:
    forbidden_roots = {
        "ctypes",
        "datetime",
        "os",
        "pathlib",
        "PyQt5",
        "PyQt6",
        "PySide6",
        "requests",
        "socket",
        "subprocess",
        "sys",
        "tempfile",
        "time",
        "urllib",
    }
    forbidden_packages = {"cli", "gui", "io", "reporting"}
    violations: list[str] = []
    for path in sorted(ORCHESTRATION_DIR.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        relative = path.relative_to(ROOT).as_posix()
        for name in _imported_names(tree):
            root_name = name.lstrip(".").split(".")[0]
            if root_name in forbidden_roots:
                violations.append(f"{relative} imports {name}")
            if name.startswith("jointbution."):
                top = name[len("jointbution.") :].split(".", 1)[0]
                if top in forbidden_packages:
                    violations.append(f"{relative} imports {name}")
    assert violations == []


def test_core_package_exports_stage_a_contracts() -> None:
    assert hasattr(jointbution.core, "Quantity")
    assert hasattr(jointbution.core, "Project")
    assert hasattr(jointbution.core, "AnalysisSettings")
    assert hasattr(jointbution.core, "ProjectDocument")
    assert hasattr(jointbution.core, "RigidPlanarDefinition")
    assert hasattr(jointbution.core, "FastenerKind")
    assert hasattr(jointbution.core, "MaterialFamily")


def test_core_package_exports_assessment_contracts() -> None:
    assert hasattr(jointbution.core, "AssessmentCheck")
    assert hasattr(jointbution.core, "AssessmentSource")
    assert hasattr(jointbution.core, "AssessmentSummary")
    assert hasattr(jointbution.core, "AllowableDefinition")
    assert hasattr(jointbution.core, "QuantityRange")
    assert hasattr(jointbution.core, "InvalidAssessmentError")
    assert hasattr(jointbution.core, "summarize_assessment")
    assert (CORE_DIR / "assessment").is_dir()


def test_assessment_package_imports_only_pure_core_contracts() -> None:
    allowed_prefixes = (
        "jointbution.core.assessment",
        "jointbution.core.enums",
        "jointbution.core.errors",
        # Pure axial load contracts. The planar solver stays out of reach.
        "jointbution.core.loads.axial",
        "jointbution.core.quantities",
    )
    forbidden_roots = {"numpy", "pint", "pathlib", "json", "urllib"}
    violations: list[str] = []
    for path in sorted((CORE_DIR / "assessment").rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        relative = path.relative_to(ROOT).as_posix()
        for name in _imported_names(tree):
            root_name = name.lstrip(".").split(".")[0]
            if root_name in forbidden_roots:
                violations.append(f"{relative} imports {name}")
            if name == "jointbution" or name.startswith("jointbution."):
                if not name.startswith(allowed_prefixes):
                    violations.append(f"{relative} imports {name}")
    assert violations == []


def test_core_package_exports_r1_scalar_stiffness_contracts() -> None:
    assert jointbution.core.R1_METHOD_ID == "r1_scalar_stiffness"
    assert jointbution.core.R1_METHOD_REVISION == "0.1"
    assert hasattr(jointbution.core, "ScalarStiffnessFastener")
    assert hasattr(jointbution.core, "ScalarStiffnessGroupInput")
    assert hasattr(jointbution.core, "ScalarStiffnessGroupResult")
    assert hasattr(jointbution.core, "solve_scalar_stiffness_group")


def test_core_package_exports_legacy_snapshot_contracts() -> None:
    assert jointbution.core.LEGACY_R0_METHOD_ID == "legacy_spoj_sample_area_v1"
    assert jointbution.core.LEGACY_R0_METHOD_REVISION == "0.1"
    assert hasattr(jointbution.core, "LegacyNytSnapshot")
    assert hasattr(jointbution.core, "LegacyNytFastenerRecord")
    assert hasattr(jointbution.core, "LegacyNytForceRecord")


def test_io_sources_do_not_import_gui_or_qt() -> None:
    forbidden_roots = {"PyQt5", "PyQt6", "PySide6", "qtpy"}
    violations: list[str] = []
    for path in sorted(IO_DIR.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        relative = path.relative_to(ROOT).as_posix()
        for name in _imported_names(tree):
            root_name = name.lstrip(".").split(".")[0]
            if root_name in forbidden_roots:
                violations.append(f"{relative} imports {name}")
            if name == "jointbution.gui" or name.startswith("jointbution.gui."):
                violations.append(f"{relative} imports {name}")
    assert violations == []


def test_importing_io_does_not_load_gui_or_qt() -> None:
    script = """
import sys
import jointbution.io
forbidden = [
    "jointbution.gui",
    "PySide6",
    "PyQt6",
    "PyQt5",
]
loaded = [name for name in forbidden if name in sys.modules]
if loaded:
    raise SystemExit("loaded forbidden modules: " + ",".join(loaded))
"""
    result = subprocess.run(
        [sys.executable, "-c", script],
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert result.returncode == 0, result.stderr or result.stdout


def test_reporting_does_not_import_gui_qt_or_solver_modules() -> None:
    """The report repeats published results, so it has no reason to reach a method."""

    folder = ROOT / "src" / "jointbution" / "reporting"
    for path in sorted(folder.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for name in _imported_names(tree):
            assert not name.startswith(("PySide6", "jointbution.gui", "jointbution.cli")), path
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                assert not (node.module or "").startswith("jointbution.core."), path


def test_legacy_import_workflow_module_does_not_import_qt() -> None:
    script = """
import sys
import jointbution.gui.legacy_import
forbidden = ["PySide6", "PyQt6", "PyQt5"]
loaded = [name for name in forbidden if name in sys.modules]
if loaded:
    raise SystemExit("loaded forbidden modules: " + ",".join(loaded))
"""
    result = subprocess.run(
        [sys.executable, "-c", script],
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert result.returncode == 0, result.stderr or result.stdout


def test_presenter_module_does_not_import_qt() -> None:
    script = """
import sys
import jointbution.gui.presenter
forbidden = ["PySide6", "PyQt6", "PyQt5"]
loaded = [name for name in forbidden if name in sys.modules]
if loaded:
    raise SystemExit("loaded forbidden modules: " + ",".join(loaded))
"""
    result = subprocess.run(
        [sys.executable, "-c", script],
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert result.returncode == 0, result.stderr or result.stdout


def test_gui_does_not_implement_solver_equations() -> None:
    forbidden_modules = {
        "jointbution.core.physics",
        "jointbution.core.physics.r0",
        "jointbution.core.physics.r1",
    }
    forbidden_names = {
        "solve_rigid_planar_group",
        "solve_scalar_stiffness_group",
    }
    violations: list[str] = []
    for path in sorted(GUI_DIR.rglob("*.py")):
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=str(path))
        relative = path.relative_to(ROOT).as_posix()
        for name in _imported_names(tree):
            if name in forbidden_modules or name.startswith("jointbution.core.physics."):
                violations.append(f"{relative} imports {name}")
            if name in forbidden_names:
                violations.append(f"{relative} imports {name}")
        for node in ast.walk(tree):
            if isinstance(node, ast.Name) and node.id in forbidden_names:
                violations.append(f"{relative} names {node.id}")
            if isinstance(node, ast.Attribute) and node.attr in forbidden_names:
                violations.append(f"{relative} names {node.attr}")
        if path.name == "canvas.py":
            if "jointbution.orchestration" in source:
                violations.append(f"{relative} imports orchestration")
        if path.name == "presenter.py" and "PySide6" in source:
            violations.append(f"{relative} contains PySide6")
        if path.name in {"presenter.py", "main_window.py", "topology_editor_dialog.py"}:
            if "canonical_quantity" in source or "schema_version" in source:
                violations.append(f"{relative} copies schema or canonical mapping")
            if "diameter_mm ** 2" in source:
                violations.append(f"{relative} derives stiffness from diameter")
    assert violations == []


def test_qt_topology_dialog_does_not_construct_domain_or_infer() -> None:
    path = GUI_DIR / "topology_editor_dialog.py"
    source = path.read_text(encoding="utf-8")
    forbidden_snippets = (
        "MetalJointAssessmentInput(",
        "MemberDefinition(",
        "StackLayerDefinition(",
        "ShearPlaneDefinition(",
        "FastenerAssessmentDefinition(",
        "FastenerShearPlane(",
        "Quantity(",
        "canonical_quantity",
        "schema_version",
        "relative_weight",
        "scalar_stiffness",
        "diameter_mm ** 2",
        "shear_plane_count",
        "parse_legacy_nyt_bytes",
        "convert_legacy_nyt",
    )
    violations = [
        f"topology_editor_dialog.py contains {snippet}"
        for snippet in forbidden_snippets
        if snippet in source
    ]
    assert violations == []
    assert "jointbution.core.assessment" not in source
    assert "jointbution.core.physics" not in source
    assert "jointbution.io" not in source
    assert "jointbution.orchestration" not in source


def test_assessment_package_does_not_contain_formulas_or_allowable_tables() -> None:
    snippets = (
        "RF =",
        "MS =",
        "tau_s",
        "solve_rigid_planar_group",
        "solve_scalar_stiffness_group",
        "Fsu =",
        "Fbru =",
    )
    violations: list[str] = []
    for path in sorted((CORE_DIR / "assessment").rglob("*.py")):
        source = path.read_text(encoding="utf-8")
        relative = path.relative_to(ROOT).as_posix()
        for snippet in snippets:
            if snippet in source:
                violations.append(f"{relative} contains {snippet}")
    assert violations == []


def test_io_cli_do_not_import_solver_equations() -> None:
    forbidden_modules = {
        "jointbution.core.physics",
        "jointbution.core.physics.r0",
        "jointbution.core.physics.r1",
    }
    forbidden_names = {
        "solve_rigid_planar_group",
        "solve_scalar_stiffness_group",
    }
    violations: list[str] = []
    paths = [*sorted(IO_DIR.rglob("*.py")), CLI_FILE]
    for path in paths:
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=str(path))
        relative = path.relative_to(ROOT).as_posix()
        for name in _imported_names(tree):
            if name in forbidden_modules or name.startswith("jointbution.core.physics."):
                violations.append(f"{relative} imports {name}")
            if name in forbidden_names:
                violations.append(f"{relative} imports {name}")
        for node in ast.walk(tree):
            if isinstance(node, ast.Name) and node.id in forbidden_names:
                violations.append(f"{relative} names {node.id}")
            if isinstance(node, ast.Attribute) and node.attr in forbidden_names:
                violations.append(f"{relative} names {node.attr}")
    assert violations == []


def test_orchestration_does_not_copy_solver_equations() -> None:
    violations: list[str] = []
    for path in sorted(ORCHESTRATION_DIR.rglob("*.py")):
        source = path.read_text(encoding="utf-8")
        relative = path.relative_to(ROOT).as_posix()
        if "import numpy" in source or "from numpy" in source or "np.linalg" in source:
            violations.append(f"{relative} contains numpy solver code")
        if path.name == "r0.py" and "scalar_stiffness" in source:
            violations.append(f"{relative} reads scalar_stiffness")
        if path.name == "r1.py":
            if ".relative_weight" in source:
                violations.append(f"{relative} reads relative_weight")
            if "modulus" in source or "diameter" in source:
                violations.append(f"{relative} inspects legacy strength fields")
    assert violations == []


def test_gui_does_not_copy_legacy_grammar_or_equations() -> None:
    forbidden_names = {
        "parse_legacy_nyt_bytes",
        "convert_legacy_nyt",
        "load_legacy_nyt_snapshot",
    }
    forbidden_snippets = (
        "COMMA_DECIMAL",
        "NON_ASCII_TOKEN",
        "shear_plane_count",
        "angle_deg",
        "diameter_mm ** 2",
        "math.radians",
        "UTF8_BOM",
        "_ASCII_NUMBER",
    )
    violations: list[str] = []
    for path in sorted(GUI_DIR.rglob("*.py")):
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=str(path))
        relative = path.relative_to(ROOT).as_posix()
        for name in _imported_names(tree):
            imported = name.rsplit(".", 1)[-1]
            if imported in forbidden_names:
                violations.append(f"{relative} imports {name}")
        for node in ast.walk(tree):
            if isinstance(node, ast.Name) and node.id in forbidden_names:
                violations.append(f"{relative} names {node.id}")
            if isinstance(node, ast.Attribute) and node.attr in forbidden_names:
                violations.append(f"{relative} names {node.attr}")
        for snippet in forbidden_snippets:
            if snippet in source:
                violations.append(f"{relative} contains {snippet}")
    assert violations == []


def test_source_and_tests_contain_no_nyt_or_out_fixtures() -> None:
    found: list[str] = []
    for base in (CORE_DIR.parent, ROOT / "tests"):
        for path in base.rglob("*"):
            if path.is_file() and path.suffix.lower() in {".nyt", ".out"}:
                found.append(path.relative_to(ROOT).as_posix())
    assert found == []
