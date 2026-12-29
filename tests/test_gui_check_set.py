"""The stored check set is explicit and a policy change is one revision."""

from __future__ import annotations

import json
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication, QComboBox, QPushButton, QRadioButton

from jointbution.core import (
    AllowableBasisMode,
    AssessmentCheckSet,
    AssessmentSettings,
    StatisticalBasis,
)
from jointbution.gui.allowables_dialog import AllowablesDialog
from jointbution.gui.presenter import EditorSession, GuiError
from jointbution.i18n import translate
from jointbution.io.errors import NytxError
from jointbution.io.project_json import dumps_nytx, loads_nytx


def _en(key: str, **values: object) -> str:
    return translate("en", key, **values)


def test_the_stored_check_set_survives_a_policy_change() -> None:
    session = EditorSession()
    revision = session.document.input_revision
    frozen = session.document
    session.set_check_set(AssessmentCheckSet.PUBLIC_NASA_MIL)
    assert session.document is frozen

    session.set_assessment_settings(
        AllowableBasisMode.STATISTICAL_BASIS,
        StatisticalBasis.B_BASIS,
    )
    kept = session.document.assessment_settings
    assert kept.check_set is AssessmentCheckSet.PUBLIC_NASA_MIL
    assert kept.allowable_basis_mode is AllowableBasisMode.STATISTICAL_BASIS
    assert kept.required_statistical_basis is StatisticalBasis.B_BASIS
    assert session.document.input_revision == revision + 1


def test_policy_apply_is_one_revision(qapp: QApplication) -> None:
    session = EditorSession()
    revision = session.document.input_revision
    dialog = AllowablesDialog(session, translator=_en)
    statistical = dialog.findChild(QRadioButton, "allowables_mode_statistical_basis")
    combo = dialog.findChild(QComboBox, "allowables_required_basis")
    apply_button = dialog.findChild(QPushButton, "allowables_apply_policy")
    assert statistical is not None and combo is not None and apply_button is not None

    statistical.setChecked(True)
    basis_index = combo.findData(StatisticalBasis.B_BASIS.value)
    assert basis_index >= 0
    combo.setCurrentIndex(basis_index)
    apply_button.click()
    qapp.processEvents()
    assert session.document.input_revision == revision + 1
    assert session.document.assessment_settings == AssessmentSettings(
        AllowableBasisMode.STATISTICAL_BASIS,
        StatisticalBasis.B_BASIS,
        AssessmentCheckSet.PUBLIC_NASA_MIL,
    )
    frozen = session.document
    apply_button.click()
    qapp.processEvents()
    assert session.document is frozen
    assert session.document.input_revision == revision + 1

    before = session.document
    try:
        session.set_assessment_policy(
            AllowableBasisMode.SINGLE_VALUE,
            StatisticalBasis.B_BASIS,
            AssessmentCheckSet.PUBLIC_NASA_MIL,
        )
    except GuiError as exc:
        assert exc.code == "UNEXPECTED_REQUIRED_STATISTICAL_BASIS"
    else:
        raise AssertionError("single value with a basis must be rejected")
    assert session.document is before
    dialog.close()


def test_an_unknown_check_set_in_a_project_file_is_refused() -> None:
    payload = json.loads(dumps_nytx(EditorSession().document))
    assert payload["assessment_settings"]["check_set"] == "public_nasa_mil"
    payload["assessment_settings"]["check_set"] = "another_set"
    with pytest.raises(NytxError):
        loads_nytx(json.dumps(payload))
