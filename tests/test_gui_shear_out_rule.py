"""Shear-out length rule is part of the one policy transaction."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QPushButton, QRadioButton

from jointbution.core import (
    AllowableBasisMode,
    AssessmentCheckSet,
    ShearOutLengthRule,
    StatisticalBasis,
)
from jointbution.gui.allowables_dialog import AllowablesDialog
from jointbution.gui.presenter import EditorSession
from jointbution.i18n import translate


def _en(key: str, **values: object) -> str:
    return translate("en", key, **values)


def test_rule_change_with_check_set_is_one_revision_and_none_keeps_it() -> None:
    session = EditorSession()
    revision = session.document.input_revision
    session.set_assessment_policy(
        AllowableBasisMode.SINGLE_VALUE,
        None,
        AssessmentCheckSet.PUBLIC_NASA_MIL,
        shear_out_length_rule=ShearOutLengthRule.FORTY_DEGREE,
    )
    assert session.document.input_revision == revision + 1
    settings = session.document.assessment_settings
    assert settings.shear_out_length_rule is ShearOutLengthRule.FORTY_DEGREE
    assert settings.check_set is AssessmentCheckSet.PUBLIC_NASA_MIL
    assert settings.allowable_basis_mode is AllowableBasisMode.SINGLE_VALUE

    frozen = session.document
    session.set_assessment_policy(
        AllowableBasisMode.SINGLE_VALUE,
        None,
        AssessmentCheckSet.PUBLIC_NASA_MIL,
        shear_out_length_rule=ShearOutLengthRule.FORTY_DEGREE,
    )
    assert session.document is frozen
    assert session.document.input_revision == revision + 1

    session.set_assessment_policy(
        AllowableBasisMode.STATISTICAL_BASIS,
        StatisticalBasis.A_BASIS,
        AssessmentCheckSet.PUBLIC_NASA_MIL,
        shear_out_length_rule=None,
    )
    kept = session.document.assessment_settings
    assert kept.shear_out_length_rule is ShearOutLengthRule.FORTY_DEGREE
    assert kept.check_set is AssessmentCheckSet.PUBLIC_NASA_MIL
    assert kept.allowable_basis_mode is AllowableBasisMode.STATISTICAL_BASIS
    assert kept.required_statistical_basis is StatisticalBasis.A_BASIS
    assert session.document.input_revision == revision + 2

    unchanged = session.document
    session.set_assessment_policy(
        AllowableBasisMode.STATISTICAL_BASIS,
        StatisticalBasis.A_BASIS,
        AssessmentCheckSet.PUBLIC_NASA_MIL,
        shear_out_length_rule=None,
    )
    assert session.document is unchanged


def test_dialog_radios_reflect_and_apply_the_rule(qapp: QApplication) -> None:
    session = EditorSession()
    dialog = AllowablesDialog(session, translator=_en)
    dialog.show()
    qapp.processEvents()
    edge = dialog.findChild(QRadioButton, "allowables_shear_out_edge_minus_radius")
    forty = dialog.findChild(QRadioButton, "allowables_shear_out_forty_degree")
    apply_button = dialog.findChild(QPushButton, "allowables_apply_policy")
    assert edge is not None and forty is not None
    assert apply_button is not None
    assert edge.isChecked() is True
    assert forty.isChecked() is False
    assert edge.text() == _en("gui.allowables.radio.shear_out_edge_minus_radius")
    assert forty.text() == _en("gui.allowables.radio.shear_out_forty_degree")
    assert "\u2212" in edge.text()
    assert "\u00b7" in forty.text()

    revision = session.document.input_revision
    forty.setChecked(True)
    apply_button.click()
    qapp.processEvents()
    assert session.document.input_revision == revision + 1
    applied = session.document.assessment_settings
    assert applied.shear_out_length_rule is ShearOutLengthRule.FORTY_DEGREE
    assert applied.check_set is AssessmentCheckSet.PUBLIC_NASA_MIL
    assert forty.isChecked() is True

    frozen = session.document
    apply_button.click()
    qapp.processEvents()
    assert session.document is frozen
    dialog.close()
