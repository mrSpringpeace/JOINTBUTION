"""GUI method selector and R1 scalar-stiffness authoring."""

from __future__ import annotations

import os
import threading
import time
from dataclasses import replace
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtGui import QAction, QStandardItemModel
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QLabel,
    QPushButton,
    QTableWidget,
)

from conftest import isolated_gui_preferences, make_r1_a01_document, user_quantity
from jointbution.core import (
    LEGACY_NYT_FORMAT_ID,
    LEGACY_NYT_MAPPING_REVISION,
    LEGACY_R0_METHOD_ID,
    LEGACY_R0_METHOD_REVISION,
    R0_METHOD_ID,
    R0_METHOD_REVISION,
    R1_METHOD_ID,
    R1_METHOD_REVISION,
    AnalysisSettings,
    LegacyNytFastenerRecord,
    LegacyNytForceRecord,
    LegacyNytSnapshot,
    ProjectDocument,
    Provenance,
    Quantity,
)
from jointbution.gui.legacy_import import LegacyImportRequest
from jointbution.gui.main_window import MainWindow
from jointbution.gui.presenter import (
    METHOD_COMBO_LEGACY,
    METHOD_COMBO_R0,
    METHOD_COMBO_R1,
    MISSING_STIFFNESS,
    NON_FINITE_VALUE,
    NON_POSITIVE_STIFFNESS,
    UNSUPPORTED_METHOD,
    EditorSession,
    FastenerRow,
    GuiError,
    parse_gui_optional_stiffness,
    solve_gui_job,
)
from jointbution.gui.theme import ThemeMode
from jointbution.i18n import translate
from jointbution.io import dumps_nytx
from jointbution.orchestration import FrozenR1Request, freeze_request
from test_legacy_nyt import _sanity_bytes


def _settle(qapp: QApplication, predicate: object | None = None, timeout_ms: int = 8000) -> None:
    deadline = time.monotonic() + timeout_ms / 1000.0
    while True:
        qapp.processEvents()
        if predicate is None or (callable(predicate) and predicate()):
            return
        if time.monotonic() > deadline:
            raise AssertionError("Timed out waiting for GUI events.")


def _window(qapp: QApplication, tmp_path: Path, ini_name: str = "ui-preferences.ini") -> MainWindow:
    qapp.setStyle("Fusion")
    return MainWindow(preferences=isolated_gui_preferences(tmp_path, ini_name))


def _close(window: MainWindow) -> None:
    window._confirm_discard = lambda: True
    window.close()


def _header_texts(table: QTableWidget) -> list[str]:
    texts: list[str] = []
    for index in range(table.columnCount()):
        item = table.horizontalHeaderItem(index)
        texts.append(item.text() if item is not None else "")
    return texts


def _fastener_rows(session: EditorSession) -> tuple[FastenerRow, ...]:
    return tuple(
        FastenerRow(
            fastener_id=item.fastener_id,
            x_mm=item.x.convert_to("mm").value,
            y_mm=item.y.convert_to("mm").value,
            weight=item.relative_weight.convert_to("dimensionless").value,
            scalar_stiffness_n_per_mm=(
                None
                if item.scalar_stiffness is None
                else item.scalar_stiffness.convert_to("N/mm").value
            ),
        )
        for item in session.document.analysis_input.fasteners
    )


def _with_stiffness(rows: tuple[FastenerRow, ...], value: float) -> tuple[FastenerRow, ...]:
    return tuple(
        FastenerRow(row.fastener_id, row.x_mm, row.y_mm, row.weight, value) for row in rows
    )


def _legacy_snapshot() -> LegacyNytSnapshot:
    fasteners = []
    for index, (x_mm, y_mm) in enumerate(
        ((25.0, 25.0), (-25.0, 25.0), (-25.0, -25.0), (25.0, -25.0)),
        start=1,
    ):
        fasteners.append(
            LegacyNytFastenerRecord(
                fastener_id=f"F{index:03d}",
                diameter_mm=4.0,
                x_mm=x_mm,
                y_mm=y_mm,
                fastener_ultimate_mpa=400.0,
                fastener_modulus_mpa=72000.0,
                shear_plane_count=1.0,
                member_1_total_thickness_mm=2.0,
                member_1_ultimate_mpa=420.0,
                member_1_modulus_mpa=72000.0,
                member_2_thickness_mm=2.0,
                member_2_ultimate_mpa=420.0,
                member_2_modulus_mpa=72000.0,
                raw_flag="0",
            )
        )
    return LegacyNytSnapshot(
        format_id=LEGACY_NYT_FORMAT_ID,
        mapping_revision=LEGACY_NYT_MAPPING_REVISION,
        encoding="utf-8",
        title="Synthetic imported joint",
        fasteners=tuple(fasteners),
        forces=(
            LegacyNytForceRecord(
                load_id="L001",
                magnitude_n=0.0,
                application_x_mm=0.0,
                application_y_mm=0.0,
                angle_deg=0.0,
            ),
        ),
        free_moment_n_mm=0.0,
    )


def _legacy_document() -> ProjectDocument:
    from jointbution.gui.presenter import make_default_si_r0_document

    return replace(
        make_default_si_r0_document(),
        analysis_settings=AnalysisSettings(
            method_id=LEGACY_R0_METHOD_ID,
            method_revision=LEGACY_R0_METHOD_REVISION,
        ),
        legacy_import=_legacy_snapshot(),
    )


def _result_numbers(table: QTableWidget) -> list[tuple[str, str, str]]:
    rows: list[tuple[str, str, str]] = []
    for row in range(table.rowCount()):
        first = table.item(row, 1)
        second = table.item(row, 2)
        third = table.item(row, 3)
        rows.append(
            (
                first.text() if first is not None else "",
                second.text() if second is not None else "",
                third.text() if third is not None else "",
            )
        )
    return rows


def _combo_item_ids(combo: QComboBox) -> list[object]:
    return [combo.itemData(index) for index in range(combo.count())]


def test_optional_stiffness_parse_and_row_round_trip() -> None:
    session = EditorSession()
    prior = session.document
    rows = _fastener_rows(session)
    assert all(row.scalar_stiffness_n_per_mm is None for row in rows)

    assert parse_gui_optional_stiffness("") is None
    assert parse_gui_optional_stiffness("   ") is None
    assert parse_gui_optional_stiffness("1000") == 1000.0

    with pytest.raises(GuiError) as comma:
        parse_gui_optional_stiffness("1,5")
    assert comma.value.code == NON_FINITE_VALUE
    with pytest.raises(GuiError) as nonfinite:
        parse_gui_optional_stiffness("nan")
    assert nonfinite.value.code == NON_FINITE_VALUE
    with pytest.raises(GuiError) as infinite:
        parse_gui_optional_stiffness("inf")
    assert infinite.value.code == NON_FINITE_VALUE
    with pytest.raises(GuiError) as zero:
        parse_gui_optional_stiffness("0")
    assert zero.value.code == NON_POSITIVE_STIFFNESS
    with pytest.raises(GuiError) as negative:
        parse_gui_optional_stiffness("-1")
    assert negative.value.code == NON_POSITIVE_STIFFNESS

    with pytest.raises(GuiError) as zero_row:
        session.replace_fasteners(
            (
                FastenerRow(rows[0].fastener_id, rows[0].x_mm, rows[0].y_mm, rows[0].weight, 0.0),
                *rows[1:],
            )
        )
    assert zero_row.value.code == NON_POSITIVE_STIFFNESS
    assert session.document is prior
    assert session.dirty is False
    assert session.result is None
    assert session.document.input_revision == 0

    with pytest.raises(GuiError) as negative_row:
        session.replace_fasteners(
            (
                FastenerRow(rows[0].fastener_id, rows[0].x_mm, rows[0].y_mm, rows[0].weight, -5.0),
                *rows[1:],
            )
        )
    assert negative_row.value.code == NON_POSITIVE_STIFFNESS
    assert session.document is prior

    with pytest.raises(GuiError) as nan_row:
        session.replace_fasteners(
            (
                FastenerRow(
                    rows[0].fastener_id,
                    rows[0].x_mm,
                    rows[0].y_mm,
                    rows[0].weight,
                    float("nan"),
                ),
                *rows[1:],
            )
        )
    assert nan_row.value.code == NON_FINITE_VALUE
    assert session.document is prior

    session.replace_fasteners(_with_stiffness(rows, 1000.0))
    stored = session.document.analysis_input.fasteners[0].scalar_stiffness
    assert stored is not None
    assert stored.value == 1000.0
    assert stored.unit == "N/mm"
    assert stored.provenance is Provenance.USER_PROVIDED
    round_trip = _fastener_rows(session)
    assert [row.scalar_stiffness_n_per_mm for row in round_trip] == [1000.0, 1000.0, 1000.0, 1000.0]


def test_unchanged_stiffness_preserves_quantity_blank_clears_outside_r1() -> None:
    document = make_r1_a01_document()
    decorated = Quantity(
        value=1000.0,
        unit="N/mm",
        provenance=Provenance.IMPORTED_LEGACY,
        confidence=0.4,
        source="synthetic-source",
        warnings=("synthetic-warning",),
    )
    fasteners = tuple(
        replace(item, scalar_stiffness=decorated) for item in document.analysis_input.fasteners
    )
    session = EditorSession(
        replace(document, analysis_input=replace(document.analysis_input, fasteners=fasteners))
    )
    rows = list(_fastener_rows(session))
    rows[0] = FastenerRow(rows[0].fastener_id, 12.0, rows[0].y_mm, rows[0].weight, 1000.0)
    session.replace_fasteners(tuple(rows))
    preserved = session.document.analysis_input.fasteners[0].scalar_stiffness
    assert preserved is decorated
    assert preserved.provenance is Provenance.IMPORTED_LEGACY
    assert preserved.source == "synthetic-source"
    assert preserved.warnings == ("synthetic-warning",)
    assert preserved.confidence == 0.4
    assert preserved.unit == "N/mm"

    changed_rows = list(_fastener_rows(session))
    changed_rows[0] = FastenerRow(
        changed_rows[0].fastener_id,
        changed_rows[0].x_mm,
        changed_rows[0].y_mm,
        changed_rows[0].weight,
        750.0,
    )
    session.replace_fasteners(tuple(changed_rows))
    authored = session.document.analysis_input.fasteners[0].scalar_stiffness
    assert authored is not decorated
    assert authored is not None
    assert authored.value == 750.0
    assert authored.unit == "N/mm"
    assert authored.provenance is Provenance.USER_PROVIDED
    assert authored.source is None
    assert authored.warnings == ()

    with pytest.raises(GuiError) as missing:
        session.replace_fasteners(
            (
                FastenerRow(
                    changed_rows[0].fastener_id,
                    changed_rows[0].x_mm,
                    changed_rows[0].y_mm,
                    changed_rows[0].weight,
                    None,
                ),
                *changed_rows[1:],
            )
        )
    assert missing.value.code == MISSING_STIFFNESS
    assert session.document.analysis_input.fasteners[0].scalar_stiffness is authored

    session.set_analysis_method(R0_METHOD_ID, R0_METHOD_REVISION)
    cleared_rows = list(_fastener_rows(session))
    cleared_rows[0] = FastenerRow(
        cleared_rows[0].fastener_id,
        cleared_rows[0].x_mm,
        cleared_rows[0].y_mm,
        cleared_rows[0].weight,
        None,
    )
    session.replace_fasteners(tuple(cleared_rows))
    assert session.document.analysis_input.fasteners[0].scalar_stiffness is None
    assert session.document.analysis_input.fasteners[1].scalar_stiffness is not None


def test_method_state_machine_is_atomic_and_preserves_stiffness() -> None:
    session = EditorSession()
    job = session.prepare_run()
    session.accept_run(job, solve_gui_job(job))
    prior = session.document
    prior_result = session.result
    revision = session.document.input_revision
    snapshot = session.document.legacy_import

    with pytest.raises(GuiError) as missing:
        session.set_analysis_method(R1_METHOD_ID, R1_METHOD_REVISION)
    assert missing.value.code == MISSING_STIFFNESS
    assert session.document is prior
    assert session.result is prior_result
    assert session.dirty is False
    assert session.document.input_revision == revision

    with pytest.raises(GuiError) as unknown:
        session.set_analysis_method("not-a-method", "0.1")
    assert unknown.value.code == UNSUPPORTED_METHOD
    assert session.document is prior
    with pytest.raises(GuiError) as legacy:
        session.set_analysis_method(LEGACY_R0_METHOD_ID, LEGACY_R0_METHOD_REVISION)
    assert legacy.value.code == UNSUPPORTED_METHOD
    assert session.document is prior
    with pytest.raises(GuiError) as wrong_revision:
        session.set_analysis_method(R0_METHOD_ID, "9.9")
    assert wrong_revision.value.code == UNSUPPORTED_METHOD
    assert session.document is prior

    session.replace_fasteners(_with_stiffness(_fastener_rows(session), 1000.0))
    after_stiffness = session.document
    originals = tuple(item.scalar_stiffness for item in after_stiffness.analysis_input.fasteners)
    assert all(item is not None for item in originals)
    session.set_analysis_method(R1_METHOD_ID, R1_METHOD_REVISION)
    assert session.document.analysis_settings.method_id == R1_METHOD_ID
    assert session.document.analysis_settings.method_revision == R1_METHOD_REVISION
    assert session.document.input_revision == after_stiffness.input_revision + 1
    assert session.dirty is True
    assert session.result is None
    session.set_analysis_method(R1_METHOD_ID, R1_METHOD_REVISION)
    assert session.document.input_revision == after_stiffness.input_revision + 1

    session.set_analysis_method(R0_METHOD_ID, R0_METHOD_REVISION)
    assert session.document.analysis_settings.method_id == R0_METHOD_ID
    session.set_analysis_method(R1_METHOD_ID, R1_METHOD_REVISION)
    restored = tuple(item.scalar_stiffness for item in session.document.analysis_input.fasteners)
    assert restored == originals
    assert all(left is right for left, right in zip(restored, originals, strict=True))
    assert session.document.legacy_import is snapshot

    imported = EditorSession(_legacy_document())
    assert imported.document.analysis_settings.method_id == LEGACY_R0_METHOD_ID
    imported.set_analysis_method(LEGACY_R0_METHOD_ID, LEGACY_R0_METHOD_REVISION)
    assert imported.document.input_revision == 0
    assert imported.dirty is False
    rows = _fastener_rows(imported)
    assert all(row.scalar_stiffness_n_per_mm is None for row in rows)
    imported.replace_fasteners(rows)
    assert imported.document.input_revision == 0
    preserved_snapshot = imported.document.legacy_import
    imported.set_analysis_method(R0_METHOD_ID, R0_METHOD_REVISION)
    assert imported.document.analysis_settings.method_id == R0_METHOD_ID
    assert imported.document.legacy_import is preserved_snapshot
    with pytest.raises(GuiError) as reassign:
        imported.set_analysis_method(LEGACY_R0_METHOD_ID, LEGACY_R0_METHOD_REVISION)
    assert reassign.value.code == UNSUPPORTED_METHOD
    assert imported.document.analysis_settings.method_id == R0_METHOD_ID
    assert imported.document.legacy_import is preserved_snapshot


def test_method_combo_and_stiffness_column_sync(
    qapp: QApplication, tmp_path: Path
) -> None:
    window = _window(qapp, tmp_path)
    combo = window.findChild(QComboBox, "analysis_method_combo")
    label = window.findChild(QLabel, "analysis_method_label")
    hint = window.findChild(QLabel, "analysis_method_hint")
    fastener_table = window.findChild(QTableWidget, "fastener_table")
    assert combo is not None
    assert label is not None
    assert hint is not None
    assert fastener_table is not None
    assert combo.objectName() == "analysis_method_combo"
    assert label.objectName() == "analysis_method_label"
    assert combo.count() == 3
    assert _combo_item_ids(combo) == [METHOD_COMBO_R0, METHOD_COMBO_R1, METHOD_COMBO_LEGACY]
    assert combo.currentData() == METHOD_COMBO_R0
    english_r0 = combo.itemText(0)
    english_r1 = combo.itemText(1)
    english_legacy = combo.itemText(2)
    assert english_r0 != english_r1
    assert "relative" in english_r0.lower()
    assert "stiffness" in english_r1.lower()
    assert fastener_table.columnCount() == 5
    assert _header_texts(fastener_table) == ["ID", "X [mm]", "Y [mm]", "Weight", "k [N/mm]"]
    stiffness_header = fastener_table.horizontalHeaderItem(4)
    assert stiffness_header is not None
    assert "Weight" in stiffness_header.toolTip()
    assert "R1" in hint.text()
    for row in range(fastener_table.rowCount()):
        cell = fastener_table.item(row, 4)
        assert cell is not None
        assert cell.text() == ""
    model = combo.model()
    assert isinstance(model, QStandardItemModel)
    legacy_item = model.item(2)
    assert legacy_item is not None
    assert legacy_item.isEnabled() is False
    revision = window.session.document.input_revision
    serialized = dumps_nytx(window.session.document)
    combo.setCurrentIndex(2)
    _settle(qapp)
    assert combo.currentData() == METHOD_COMBO_R0
    assert window.session.document.analysis_settings.method_id == R0_METHOD_ID
    assert window.session.document.input_revision == revision
    assert dumps_nytx(window.session.document) == serialized

    window.set_locale("cs")
    _settle(qapp)
    assert _combo_item_ids(combo) == [METHOD_COMBO_R0, METHOD_COMBO_R1, METHOD_COMBO_LEGACY]
    assert combo.itemText(0) != english_r0
    assert combo.itemText(1) != english_r1
    assert combo.itemText(2) != english_legacy
    assert combo.currentData() == METHOD_COMBO_R0
    assert dumps_nytx(window.session.document) == serialized
    assert _header_texts(fastener_table)[4] == "k [N/mm]"
    window.set_locale("en")
    _close(window)

    r1_path = tmp_path / "r1.nytx"
    r1_path.write_text(dumps_nytx(make_r1_a01_document()), encoding="utf-8", newline="\n")
    opened = _window(qapp, tmp_path, "open-r1.ini")
    opened.open_path(r1_path)
    opened_combo = opened.findChild(QComboBox, "analysis_method_combo")
    opened_table = opened.findChild(QTableWidget, "fastener_table")
    assert opened_combo is not None
    assert opened_table is not None
    assert opened_combo.currentData() == METHOD_COMBO_R1
    assert opened.session.dirty is False
    assert opened.session.document.input_revision == 0
    for row in range(opened_table.rowCount()):
        cell = opened_table.item(row, 4)
        assert cell is not None
        assert cell.text() == "1000"
    _close(opened)

    source = tmp_path / "synthetic-import.nyt"
    source.write_bytes(_sanity_bytes("utf-8"))
    target = tmp_path / "imported.nytx"
    imported = _window(qapp, tmp_path, "import.ini")
    before_import = dumps_nytx(imported.session.document)
    imported.import_legacy_path(
        LegacyImportRequest(
            source=source,
            target=target,
            project_id="synthetic-legacy-0012",
            encoding="utf-8",
            project_name=None,
        )
    )
    imported_combo = imported.findChild(QComboBox, "analysis_method_combo")
    imported_table = imported.findChild(QTableWidget, "fastener_table")
    assert imported_combo is not None
    assert imported_table is not None
    assert dumps_nytx(imported.session.document) != before_import
    assert imported_combo.currentData() == METHOD_COMBO_LEGACY
    assert imported.session.document.analysis_settings.method_id == LEGACY_R0_METHOD_ID
    assert imported.session.dirty is False
    for row in range(imported_table.rowCount()):
        cell = imported_table.item(row, 4)
        assert cell is not None
        assert cell.text() == ""
    imported.new_document()
    assert imported_combo.currentData() == METHOD_COMBO_R0
    assert imported.session.document.analysis_settings.method_id == R0_METHOD_ID
    _close(imported)


def test_stiffness_cell_edit_dirties_and_clears_result(
    qapp: QApplication, tmp_path: Path
) -> None:
    source = tmp_path / "r1-edit.nytx"
    source.write_text(dumps_nytx(make_r1_a01_document()), encoding="utf-8", newline="\n")
    window = _window(qapp, tmp_path)
    window.open_path(source)
    window.run_analysis()
    result_table = window.findChild(QTableWidget, "result_table")
    fastener_table = window.findChild(QTableWidget, "fastener_table")
    status = window.findChild(QLabel, "status_label")
    assert result_table is not None
    assert fastener_table is not None
    assert status is not None
    _settle(qapp, lambda: result_table.rowCount() == 4)
    assert window.session.result is not None
    cell = fastener_table.item(0, 4)
    assert cell is not None
    cell.setText("800")
    _settle(qapp)
    stored = window.session.document.analysis_input.fasteners[0].scalar_stiffness
    assert stored is not None
    assert stored.value == 800.0
    assert stored.unit == "N/mm"
    assert stored.provenance is Provenance.USER_PROVIDED
    assert window.session.dirty is True
    assert window.windowTitle().startswith("● ")
    assert window.session.result is None
    assert result_table.rowCount() == 0
    assert status.text() == "Modified"
    cell.setText("0")
    _settle(qapp)
    restored = window.session.document.analysis_input.fasteners[0].scalar_stiffness
    assert restored is not None
    assert restored.value == 800.0
    assert fastener_table.item(0, 4) is not None
    assert fastener_table.item(0, 4).text() == "800"
    assert status.text().startswith("NON_POSITIVE_STIFFNESS")
    _close(window)


def test_add_fastener_prompt_cancel_invalid_and_valid(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    window = _window(qapp, tmp_path)
    fastener_table = window.findChild(QTableWidget, "fastener_table")
    add_button = window.findChild(QPushButton, "fastener_add_button")
    assert fastener_table is not None
    assert add_button is not None
    calls: list[object] = []

    def unexpected_dialog(*_args: object, **_kwargs: object) -> tuple[str, bool]:
        calls.append("r0")
        return "1", True

    monkeypatch.setattr(
        "jointbution.gui.main_window.QInputDialog.getText",
        unexpected_dialog,
    )
    add_button.click()
    _settle(qapp)
    assert calls == []
    assert fastener_table.rowCount() == 5
    last = fastener_table.item(4, 4)
    assert last is not None
    assert last.text() == ""
    assert window.session.document.analysis_input.fasteners[4].scalar_stiffness is None
    _close(window)

    source = tmp_path / "r1-add.nytx"
    source.write_text(dumps_nytx(make_r1_a01_document()), encoding="utf-8", newline="\n")
    r1 = _window(qapp, tmp_path, "r1-add.ini")
    r1.open_path(source)
    r1.run_analysis()
    result_table = r1.findChild(QTableWidget, "result_table")
    r1_table = r1.findChild(QTableWidget, "fastener_table")
    r1_add = r1.findChild(QPushButton, "fastener_add_button")
    assert result_table is not None
    assert r1_table is not None
    assert r1_add is not None
    _settle(qapp, lambda: result_table.rowCount() == 4)
    prior = r1.session.document
    prior_revision = prior.input_revision
    prior_dirty = r1.session.dirty
    prior_result = r1.session.result
    dialog_calls: list[tuple[object, object]] = []

    def cancel_dialog(*args: object, **kwargs: object) -> tuple[str, bool]:
        dialog_calls.append((args, kwargs))
        return "", False

    monkeypatch.setattr("jointbution.gui.main_window.QInputDialog.getText", cancel_dialog)
    r1_add.click()
    _settle(qapp)
    assert dialog_calls
    assert dialog_calls[0][0][4] == ""
    assert r1.session.document is prior
    assert r1.session.document.input_revision == prior_revision
    assert r1.session.dirty is prior_dirty
    assert r1.session.result is prior_result
    assert r1_table.rowCount() == 4

    def invalid_dialog(*args: object, **kwargs: object) -> tuple[str, bool]:
        dialog_calls.append((args, kwargs))
        return "0", True

    monkeypatch.setattr("jointbution.gui.main_window.QInputDialog.getText", invalid_dialog)
    r1_add.click()
    _settle(qapp)
    assert r1.session.document is prior
    assert r1.session.document.input_revision == prior_revision
    assert r1.session.result is prior_result
    assert r1_table.rowCount() == 4

    def blank_dialog(*args: object, **kwargs: object) -> tuple[str, bool]:
        dialog_calls.append((args, kwargs))
        return "", True

    monkeypatch.setattr("jointbution.gui.main_window.QInputDialog.getText", blank_dialog)
    r1_add.click()
    _settle(qapp)
    assert r1.session.document is prior
    assert r1_table.rowCount() == 4

    def valid_dialog(*args: object, **kwargs: object) -> tuple[str, bool]:
        dialog_calls.append((args, kwargs))
        return "750", True

    monkeypatch.setattr("jointbution.gui.main_window.QInputDialog.getText", valid_dialog)
    r1_add.click()
    _settle(qapp)
    assert r1_table.rowCount() == 5
    added = r1.session.document.analysis_input.fasteners[-1]
    assert added.fastener_id == "F001"
    assert added.scalar_stiffness is not None
    assert added.scalar_stiffness.value == 750.0
    assert added.scalar_stiffness.unit == "N/mm"
    assert added.scalar_stiffness.provenance is Provenance.USER_PROVIDED
    stiffness_cell = r1_table.item(4, 4)
    assert stiffness_cell is not None
    assert stiffness_cell.text() == "750"
    r1.set_locale("cs")
    _settle(qapp)

    def capture_cs(*args: object, **kwargs: object) -> tuple[str, bool]:
        dialog_calls.append((args, kwargs))
        return "", False

    monkeypatch.setattr("jointbution.gui.main_window.QInputDialog.getText", capture_cs)
    r1_add.click()
    _settle(qapp)
    title = dialog_calls[-1][0][1]
    prompt = dialog_calls[-1][0][2]
    assert title == translate("cs", "gui.dialog.stiffness_title")
    assert prompt == translate("cs", "gui.dialog.stiffness_prompt")
    assert title != translate("en", "gui.dialog.stiffness_title")
    _close(r1)


def test_gui_authored_r1_save_run_and_hash_discrimination(
    qapp: QApplication, tmp_path: Path
) -> None:
    window = _window(qapp, tmp_path)
    fastener_table = window.findChild(QTableWidget, "fastener_table")
    force_table = window.findChild(QTableWidget, "force_table")
    combo = window.findChild(QComboBox, "analysis_method_combo")
    result_table = window.findChild(QTableWidget, "result_table")
    assert fastener_table is not None
    assert force_table is not None
    assert combo is not None
    assert result_table is not None
    for row in range(4):
        cell = fastener_table.item(row, 4)
        assert cell is not None
        cell.setText("1000")
        _settle(qapp)
    fx = force_table.item(0, 1)
    assert fx is not None
    fx.setText("10000")
    _settle(qapp)
    combo.setCurrentIndex(combo.findData(METHOD_COMBO_R1))
    _settle(qapp)
    assert window.session.document.analysis_settings.method_id == R1_METHOD_ID
    assert window.session.document.analysis_settings.method_revision == R1_METHOD_REVISION
    path = tmp_path / "authored-r1.nytx"
    snapshot = dumps_nytx(window.session.document)
    window.save_path(path)
    assert path.read_text(encoding="utf-8") == snapshot
    reopened = _window(qapp, tmp_path, "reopen.ini")
    reopened.open_path(path)
    assert dumps_nytx(reopened.session.document) == snapshot
    assert reopened.session.dirty is False
    reopened.run_analysis()
    reopened_results = reopened.findChild(QTableWidget, "result_table")
    assert reopened_results is not None
    _settle(qapp, lambda: reopened_results.rowCount() == 4)
    job = reopened.last_finished_job
    assert job is not None
    assert job.method_id == R1_METHOD_ID
    assert isinstance(job.request, FrozenR1Request)
    assert reopened.session.result is not None
    assert reopened.session.result.run.method_id == R1_METHOD_ID
    assert reopened_results.rowCount() == 4
    baseline_hash = freeze_request(reopened.session.document).input_hash
    baseline_numbers = _result_numbers(reopened_results)

    weight = reopened.findChild(QTableWidget, "fastener_table")
    assert weight is not None
    weight_cell = weight.item(0, 3)
    assert weight_cell is not None
    weight_cell.setText("2")
    _settle(qapp)
    assert freeze_request(reopened.session.document).input_hash == baseline_hash
    reopened.run_analysis()
    _settle(qapp, lambda: reopened_results.rowCount() == 4)
    assert _result_numbers(reopened_results) == baseline_numbers

    stiffness_cell = weight.item(0, 4)
    assert stiffness_cell is not None
    stiffness_cell.setText("2000")
    _settle(qapp)
    changed_hash = freeze_request(reopened.session.document).input_hash
    assert changed_hash != baseline_hash
    reopened.run_analysis()
    _settle(qapp, lambda: reopened_results.rowCount() == 4)
    assert _result_numbers(reopened_results) != baseline_numbers
    _close(window)
    _close(reopened)


def test_method_and_stiffness_edits_during_delayed_run_are_stale(
    qapp: QApplication, tmp_path: Path
) -> None:
    source = tmp_path / "r1-stale.nytx"
    source.write_text(dumps_nytx(make_r1_a01_document()), encoding="utf-8", newline="\n")
    window = _window(qapp, tmp_path)
    window.open_path(source)
    gate = threading.Event()
    window.solve_gate = gate
    window.run_analysis()
    fastener_table = window.findChild(QTableWidget, "fastener_table")
    result_table = window.findChild(QTableWidget, "result_table")
    status = window.findChild(QLabel, "status_label")
    assert fastener_table is not None
    assert result_table is not None
    assert status is not None
    cell = fastener_table.item(0, 4)
    assert cell is not None
    cell.setText("900")
    _settle(qapp)
    assert window.session.dirty is True
    assert window.session.result is None
    assert result_table.rowCount() == 0
    assert status.text() == "Stale"
    gate.set()
    _settle(qapp, lambda: window.action_run.isEnabled())
    assert window.session.result is None
    assert result_table.rowCount() == 0
    assert status.text() == "Ignored stale result"
    _close(window)

    method_window = _window(qapp, tmp_path, "method-stale.ini")
    method_window.open_path(source)
    method_gate = threading.Event()
    method_window.solve_gate = method_gate
    method_window.run_analysis()
    combo = method_window.findChild(QComboBox, "analysis_method_combo")
    method_status = method_window.findChild(QLabel, "status_label")
    method_results = method_window.findChild(QTableWidget, "result_table")
    assert combo is not None
    assert method_status is not None
    assert method_results is not None
    combo.setCurrentIndex(combo.findData(METHOD_COMBO_R0))
    _settle(qapp)
    assert method_window.session.document.analysis_settings.method_id == R0_METHOD_ID
    assert method_window.session.result is None
    assert method_status.text() == "Stale"
    method_gate.set()
    _settle(qapp, lambda: method_window.action_run.isEnabled())
    assert method_window.session.result is None
    assert method_results.rowCount() == 0
    assert method_status.text() == "Ignored stale result"
    _close(method_window)


def test_language_and_theme_preserve_method_stiffness_and_result(
    qapp: QApplication, tmp_path: Path
) -> None:
    decorated = user_quantity(
        1000.0,
        "N/mm",
        provenance=Provenance.IMPORTED_LEGACY,
        confidence=0.4,
        source="synthetic-source",
        warnings=("synthetic-warning",),
    )
    document = make_r1_a01_document()
    fasteners = tuple(
        replace(item, scalar_stiffness=decorated) for item in document.analysis_input.fasteners
    )
    document = replace(
        document,
        analysis_input=replace(document.analysis_input, fasteners=fasteners),
    )
    source = tmp_path / "r1-meta.nytx"
    source.write_text(dumps_nytx(document), encoding="utf-8", newline="\n")
    window = _window(qapp, tmp_path)
    window.open_path(source)
    window.run_analysis()
    result_table = window.findChild(QTableWidget, "result_table")
    combo = window.findChild(QComboBox, "analysis_method_combo")
    cs_action = window.findChild(QAction, "action_language_cs")
    assert result_table is not None
    assert combo is not None
    assert cs_action is not None
    _settle(qapp, lambda: result_table.rowCount() == 4)
    bundle = window.session.result
    revision = window.session.document.input_revision
    hashed = freeze_request(window.session.document).input_hash
    serialized = dumps_nytx(window.session.document)
    numbers = _result_numbers(result_table)
    original = window.session.document.analysis_input.fasteners[0].scalar_stiffness
    english_r1 = combo.itemText(combo.findData(METHOD_COMBO_R1))
    cs_action.trigger()
    _settle(qapp)
    window.set_theme_mode(ThemeMode.LIGHT)
    _settle(qapp)
    window.set_theme_mode(ThemeMode.DARK)
    _settle(qapp)
    assert combo.currentData() == METHOD_COMBO_R1
    assert combo.itemText(combo.findData(METHOD_COMBO_R1)) != english_r1
    assert window.session.document.analysis_settings.method_id == R1_METHOD_ID
    assert window.session.document.input_revision == revision
    assert freeze_request(window.session.document).input_hash == hashed
    assert dumps_nytx(window.session.document) == serialized
    assert window.session.result is bundle
    assert _result_numbers(result_table) == numbers
    preserved = window.session.document.analysis_input.fasteners[0].scalar_stiffness
    assert preserved is original
    assert preserved is not None
    assert preserved.provenance is Provenance.IMPORTED_LEGACY
    assert preserved.source == "synthetic-source"
    assert preserved.warnings == ("synthetic-warning",)
    _close(window)


def test_gui_does_not_copy_physics_or_schema_mapping() -> None:
    root = Path(__file__).resolve().parents[1] / "src" / "jointbution" / "gui"
    for name in ("presenter.py", "main_window.py", "topology_editor_dialog.py"):
        source = (root / name).read_text(encoding="utf-8")
        assert "canonical_quantity" not in source
        assert "schema_version" not in source
        assert "solve_scalar_stiffness_group" not in source
        assert "solve_rigid_planar_group" not in source
        assert "diameter_mm ** 2" not in source
        assert "scalar_stiffness=row.weight" not in source
        assert "scalar_stiffness=item.relative_weight" not in source
