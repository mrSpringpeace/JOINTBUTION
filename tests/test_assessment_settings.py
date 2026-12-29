"""Project allowable-basis policy. Matching itself is a later task."""

from dataclasses import replace

import pytest

import jointbution.core
import jointbution.core.assessment as assessment
from conftest import make_minimal_document
from jointbution.core import (
    AllowableBasisMode,
    AssessmentCheckSet,
    AssessmentSettings,
    InvalidAssessmentError,
    InvalidProjectError,
    StatisticalBasis,
)


def test_basis_policy_enums_and_records_are_exported() -> None:
    for name in (
        "AllowableBasisMode",
        "AssessmentSettings",
        "JointConfiguration",
        "StatisticalBasis",
    ):
        assert hasattr(jointbution.core, name)
        assert hasattr(assessment, name)
    assert {member.value for member in AllowableBasisMode} == {
        "single_value",
        "statistical_basis",
    }


def test_assessment_settings_rejects_strings_and_illegal_combinations() -> None:
    public = AssessmentCheckSet.PUBLIC_NASA_MIL
    with pytest.raises(InvalidAssessmentError) as mode:
        AssessmentSettings("single_value", None, public)  # type: ignore[arg-type]
    assert mode.value.code == "INVALID_ALLOWABLE_BASIS_MODE"
    with pytest.raises(InvalidAssessmentError) as basis:
        AssessmentSettings(
            AllowableBasisMode.STATISTICAL_BASIS,
            "b_basis",  # type: ignore[arg-type]
            public,
        )
    assert basis.value.code == "INVALID_REQUIRED_STATISTICAL_BASIS"
    with pytest.raises(InvalidAssessmentError) as unexpected:
        AssessmentSettings(
            AllowableBasisMode.SINGLE_VALUE,
            StatisticalBasis.A_BASIS,
            public,
        )
    assert unexpected.value.code == "UNEXPECTED_REQUIRED_STATISTICAL_BASIS"
    with pytest.raises(InvalidAssessmentError) as missing:
        AssessmentSettings(AllowableBasisMode.STATISTICAL_BASIS, None, public)
    assert missing.value.code == "MISSING_REQUIRED_STATISTICAL_BASIS"
    with pytest.raises(InvalidAssessmentError) as check_set:
        AssessmentSettings(
            AllowableBasisMode.SINGLE_VALUE,
            None,
            "public_nasa_mil",  # type: ignore[arg-type]
        )
    assert check_set.value.code == "INVALID_CHECK_SET"

    single = AssessmentSettings(AllowableBasisMode.SINGLE_VALUE, None, public)
    assert single.allowable_basis_mode is AllowableBasisMode.SINGLE_VALUE
    assert single.required_statistical_basis is None
    assert single.check_set is AssessmentCheckSet.PUBLIC_NASA_MIL
    statistical = AssessmentSettings(
        AllowableBasisMode.STATISTICAL_BASIS,
        StatisticalBasis.B_BASIS,
        public,
    )
    assert statistical.required_statistical_basis is StatisticalBasis.B_BASIS


def test_project_document_defaults_and_rejects_wrong_settings_type() -> None:
    document = make_minimal_document()
    assert document.assessment_settings == AssessmentSettings(
        AllowableBasisMode.SINGLE_VALUE,
        None,
        AssessmentCheckSet.PUBLIC_NASA_MIL,
    )
    with pytest.raises(InvalidProjectError) as exc_info:
        replace(document, assessment_settings=None)  # type: ignore[arg-type]
    assert exc_info.value.code == "INVALID_ASSESSMENT_SETTINGS_TYPE"
