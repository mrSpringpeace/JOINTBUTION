"""Build the English manuals: pictures and numbers come from runs of the program.

    python tools/build_manuals.py            # numbers, pictures and the manuals
    python tools/build_manuals.py --texts    # numbers and the manuals, pictures as they are

The texts are the Typst files in ``manuals/src``. Field names come from the English
catalog and numbers from the shipped examples, so a name or a number that the program
does not have stops the build. The pictures and numbers go to ``build/manuals``. The
PDFs go to ``manuals`` and their SHA-256 to ``assets/manifest.json``: look at every page
before you commit them. Needs ``pip install typst``; the program itself does not.
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

from jointbution import __version__
from jointbution.core import JointAssessment, ProjectDocument, Quantity
from jointbution.examples import EXAMPLE_NAMES, load_example
from jointbution.io import dumps_nytx
from jointbution.orchestration import assess_load_sets, solve_load_sets

ROOT = Path(__file__).resolve().parents[1]
SOURCES = ROOT / "manuals" / "src"
GENERATED = ROOT / "build" / "manuals"
MANIFEST = ROOT / "assets" / "manifest.json"
MANUALS = {
    "quick_guide": "JOINTBUTION_1_Quick_Guide.pdf",
    "user_guide": "JOINTBUTION_2_User_Guide.pdf",
    "worked_examples": "JOINTBUTION_3_Worked_Examples.pdf",
    "theory_manual": "JOINTBUTION_4_Theory_Manual.pdf",
}
RESULT_GROUPS = (
    "member_bearing",
    "edge_shear_out",
    "net_section",
    "fastener_tension",
    "fastener_interaction",
    "preloaded_bolts",
)
# Texts name program labels as ui("key") or path("key", "key"), without the "gui." prefix.
LABEL_CALL = re.compile(r"#?\b(?:ui|path)\(([^)]*)\)")


def thicker_sheet(document: ProjectDocument) -> ProjectDocument:
    """The change made in the quick guide: the overloaded sheet gets 2.5 mm."""

    joint = document.assessment_input
    assert joint is not None
    layers = tuple(
        replace(layer, thickness=replace(layer.thickness, value=2.5))
        if layer.thickness.value == 1.5
        else layer
        for layer in joint.stack_layers
    )
    return replace(document, assessment_input=replace(joint, stack_layers=layers))


def _rounded(value: float) -> float:
    return float(f"{value:.7g}")


def _quantities(prefix: str, item: object) -> dict[str, float]:
    """Every number of one result under ``check_id.field``, in N, mm and MPa."""

    numbers: dict[str, float] = {}
    for field in item.__dataclass_fields__:  # type: ignore[attr-defined]
        value = getattr(item, field)
        if isinstance(value, Quantity):
            numbers[f"{prefix}.{field}"] = _rounded(value.value)
        elif isinstance(value, float) and not isinstance(value, bool):
            numbers[f"{prefix}.{field}"] = _rounded(value)
    return numbers


def _assessment_numbers(assessment: JointAssessment) -> dict[str, float]:
    numbers: dict[str, float] = {}
    for item in assessment.fastener_shear:
        numbers.update(_quantities(item.check.check_id, item))
        if item.governing_reserve_factor is not None:
            numbers[f"{item.check.check_id}.reserve_factor"] = _rounded(
                item.governing_reserve_factor
            )
    for group in RESULT_GROUPS:
        for result in getattr(assessment, group):
            numbers.update(_quantities(result.check.check_id, result))
    return numbers


def _run_numbers(document: ProjectDocument) -> dict[str, dict[str, float]]:
    """Numbers of one project under its load sets."""

    run = solve_load_sets(document)
    sets: dict[str, dict[str, float]] = {}
    for entry in run.entries:
        assert entry.bundle is not None
        numbers = sets.setdefault(entry.load_set_id, {})
        for item in entry.bundle.run.result.fasteners:
            numbers[f"{item.fastener_id}.fx"] = _rounded(item.qx_n)
            numbers[f"{item.fastener_id}.fy"] = _rounded(item.qy_n)
            numbers[f"{item.fastener_id}.f"] = _rounded((item.qx_n**2 + item.qy_n**2) ** 0.5)
    if document.assessment_input is None:
        return sets
    for case in assess_load_sets(document, run).cases:
        if case.assessment is not None:
            sets[case.load_set_id].update(_assessment_numbers(case.assessment))
    return sets


def facts() -> dict[str, object]:
    """Names and numbers the manuals may use."""

    catalog = ROOT / "src" / "jointbution" / "i18n" / "locales" / "en.json"
    runs = {name: _run_numbers(load_example(name)) for name in EXAMPLE_NAMES}
    runs["overloaded_joint_2_5"] = _run_numbers(thicker_sheet(load_example("overloaded_joint")))
    notes = {name: load_example(name).project.notes for name in EXAMPLE_NAMES}
    labels = json.loads(catalog.read_text(encoding="utf-8"))
    return {"labels": labels, "runs": runs, "notes": notes}


def used_labels() -> set[str]:
    """Catalog keys that the texts name."""

    keys: set[str] = set()
    for path in SOURCES.glob("*.typ"):
        for call in LABEL_CALL.finditer(path.read_text(encoding="utf-8")):
            keys.update(f"gui.{key}" for key in re.findall(r'"([^"]+)"', call.group(1)))
    return keys


def source_digest(data: dict[str, object]) -> str:
    """SHA-256 of what the manuals are made of: the texts, the names used, the numbers."""

    labels = data["labels"]
    assert isinstance(labels, dict)
    content = {
        "version": __version__,
        "texts": {
            path.name: path.read_text(encoding="utf-8") for path in sorted(SOURCES.glob("*.typ"))
        },
        "labels": {key: labels.get(key) for key in sorted(used_labels())},
        "runs": data["runs"],
    }
    return hashlib.sha256(json.dumps(content, sort_keys=True).encode()).hexdigest()


def take_pictures() -> None:
    """Pictures of the real window and dialogs, drawn off screen in the light theme."""

    from PySide6.QtCore import QEventLoop, QSettings, Qt, QTimer
    from PySide6.QtWidgets import QTabWidget, QWidget

    from jointbution.gui.allowables_dialog import AllowablesDialog
    from jointbution.gui.app import create_application
    from jointbution.gui.load_sets_dialog import LoadSetsDialog
    from jointbution.gui.main_window import MainWindow
    from jointbution.gui.preload_dialog import PreloadDialog
    from jointbution.gui.settings import GuiPreferences
    from jointbution.gui.tension_dialog import TensionDialog
    from jointbution.gui.theme import ThemeMode
    from jointbution.gui.topology_editor_dialog import TopologyEditorDialog

    app = create_application(["manuals"])
    settings = QSettings(str(GENERATED / "settings.ini"), QSettings.Format.IniFormat)
    settings.clear()

    def shown(widget: QWidget, width: int, height: int) -> None:
        widget.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
        widget.resize(width, height)
        widget.show()
        for _ in range(5):
            app.processEvents()

    def window(
        example: str, page: str, tab: int = 1, view: int = 0, project: Path | None = None
    ) -> MainWindow:
        main = MainWindow(preferences=GuiPreferences(settings))
        main.set_theme_mode(ThemeMode.LIGHT)
        shown(main, 1420, 820)
        if project is None:
            main.open_example(example)
        else:
            main.open_path(project)
        main.show_page(page)
        loop = QEventLoop()
        main.action_run.enabledChanged.connect(lambda enabled: loop.quit() if enabled else None)
        QTimer.singleShot(20000, loop.quit)
        main.run_analysis()
        if not main.action_run.isEnabled():
            loop.exec()
        main._right_tabs.setCurrentIndex(tab)
        main._show_assessment_view(view)
        main._on_fit()
        for _ in range(5):
            app.processEvents()
        return main

    def save(widget: QWidget, name: str) -> None:
        if not widget.grab().save(str(GENERATED / f"{name}.png")):
            raise RuntimeError(f"picture not written: {name}")

    main = window("fitting_load_cases", "loads")
    save(main, "window_load_cases")
    main._load_set_combo.setCurrentIndex(main._load_set_combo.findData("All"))
    main._right_tabs.setCurrentIndex(0)
    main.action_coordinates.setChecked(True)
    app.processEvents()
    save(main, "window_forces")
    dialogs: tuple[tuple[str, Callable[[], QWidget], int, int, int], ...] = (
        ("load_sets", lambda: LoadSetsDialog(main.session, main._tr, main), 1000, 500, 0),
        ("tension_fasteners", lambda: TensionDialog(main.session, main._tr, main), 820, 420, 0),
        ("tension_loads", lambda: TensionDialog(main.session, main._tr, main), 1250, 420, 1),
        ("tension_heel", lambda: TensionDialog(main.session, main._tr, main), 820, 340, 2),
    )
    for name, build, width, height, tab in dialogs:
        dialog = build()
        shown(dialog, width, height)
        for tabs in dialog.findChildren(QTabWidget)[:1]:
            tabs.setCurrentIndex(tab)
        app.processEvents()
        save(dialog, name)
        dialog.close()

    main = window("overloaded_joint", "members")
    save(main, "window_overloaded")
    main._show_assessment_view(1)
    main._shear_check_table.selectRow(0)
    app.processEvents()
    for index, name in enumerate(("members", "stack", "fasteners", "planes", "edges", "section")):
        dialog = TopologyEditorDialog(main.session, translator=main._tr, parent=main)
        shown(dialog, 1100, 330)
        dialog._tabs.setCurrentIndex(index)
        app.processEvents()
        save(dialog, f"topology_{name}")
        dialog.close()
    changed = GENERATED / "thicker_sheet.joint"
    thicker = thicker_sheet(load_example("overloaded_joint"))
    changed.write_text(dumps_nytx(thicker), encoding="utf-8")
    after = window("overloaded_joint", "members", project=changed)
    save(after, "window_thicker")
    allowables = AllowablesDialog(main.session, translator=main._tr, parent=main)
    shown(allowables, 1100, 720)
    save(allowables, "allowables")
    allowables.close()

    main = window("nasa_preloaded_m12", "fasteners", view=1)
    main._shear_check_table.selectRow(10)  # joint slip governs
    app.processEvents()
    save(main, "window_preloaded")
    preload = PreloadDialog(main.session, main._tr, main)
    shown(preload, 760, 1130)
    save(preload, "preload")
    preload.close()


def typeset() -> None:
    """Write the PDFs and list them, with the digest of their sources."""

    import typst

    data = facts()
    GENERATED.mkdir(parents=True, exist_ok=True)
    (GENERATED / "facts.json").write_text(
        json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    for text, name in MANUALS.items():
        output = ROOT / "manuals" / name
        typst.compile(
            str(SOURCES / f"{text}.typ"),
            output=str(output),
            root=str(ROOT),
            sys_inputs={"version": __version__},
            timestamp=datetime(2026, 12, 29, tzinfo=UTC),
        )
        manifest[f"manuals/{name}"] = {
            "sha256": hashlib.sha256(output.read_bytes()).hexdigest(),
            "source": f"Typeset by tools/build_manuals.py from manuals/src/{text}.typ",
            "sources_sha256": source_digest(data),
            "license": "Apache-2.0",
        }
        print(output.relative_to(ROOT))
    MANIFEST.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8", newline="\n")


def main() -> None:
    GENERATED.mkdir(parents=True, exist_ok=True)
    if "--pictures" in sys.argv:
        take_pictures()
        return
    if "--texts" not in sys.argv:
        # A process of its own: Qt objects need not be torn down before typesetting.
        subprocess.run([sys.executable, __file__, "--pictures"], cwd=ROOT, check=True)
    typeset()


if __name__ == "__main__":
    main()
