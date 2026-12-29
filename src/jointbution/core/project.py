"""Minimal immutable project root for authored .nytx documents.

Physics results are intentionally absent. Authored distribution inputs,
optional assessment topology and frozen allowable snapshots remain explicit.
Unknown or blank identity fields are errors, not defaults. File schema version
lives in the I/O adapter, not on this domain object.
"""

from dataclasses import dataclass

from jointbution.core.assessment import (
    AssessmentSettings,
    EmbeddedAllowableSnapshot,
    MetalJointAssessmentInput,
)
from jointbution.core.assessment.enums import NetSectionTensionSource
from jointbution.core.assessment.settings import DEFAULT_ASSESSMENT_SETTINGS
from jointbution.core.definition import RigidPlanarDefinition
from jointbution.core.enums import UnitSystem
from jointbution.core.errors import InvalidAssessmentError, InvalidProjectError
from jointbution.core.legacy import LegacyNytSnapshot
from jointbution.core.loads.cases import LoadCaseDefinition, LoadCombinationDefinition


def _require_non_empty(field: str, value: str) -> str:
    if not isinstance(value, str) or value.strip() == "":
        raise InvalidProjectError(
            "EMPTY_FIELD",
            f"{field} must be a non-empty string.",
        )
    if value != value.strip():
        raise InvalidProjectError(
            "EMPTY_FIELD",
            f"{field} must not include leading or trailing whitespace.",
        )
    return value


def _optional_text(field: str, value: str | None) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or value.strip() == "":
        raise InvalidProjectError(
            "EMPTY_OPTIONAL_FIELD",
            f"{field} must be null or a non-empty string; blank is not missing.",
        )
    if value != value.strip():
        raise InvalidProjectError(
            "INVALID_FIELD_WHITESPACE",
            f"{field} must not include leading or trailing whitespace.",
        )
    return value


@dataclass(frozen=True, slots=True)
class Project:
    """Identity and display settings of a project. No analysis results."""

    project_id: str
    name: str
    part_designation: str | None
    drawing_number: str | None
    revision: str | None
    notes: str | None
    unit_system: UnitSystem

    def __post_init__(self) -> None:
        object.__setattr__(self, "project_id", _require_non_empty("project_id", self.project_id))
        object.__setattr__(self, "name", _require_non_empty("name", self.name))
        object.__setattr__(
            self,
            "part_designation",
            _optional_text("part_designation", self.part_designation),
        )
        object.__setattr__(
            self,
            "drawing_number",
            _optional_text("drawing_number", self.drawing_number),
        )
        object.__setattr__(self, "revision", _optional_text("revision", self.revision))
        object.__setattr__(self, "notes", _optional_text("notes", self.notes))
        if not isinstance(self.unit_system, UnitSystem):
            raise InvalidProjectError(
                "INVALID_UNIT_SYSTEM",
                "unit_system must be a UnitSystem enumeration member.",
            )


@dataclass(frozen=True, slots=True)
class AnalysisSettings:
    """Explicit method identity. A missing method is not inferred."""

    method_id: str
    method_revision: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "method_id", _require_non_empty("method_id", self.method_id))
        object.__setattr__(
            self,
            "method_revision",
            _require_non_empty("method_revision", self.method_revision),
        )


@dataclass(frozen=True, slots=True)
class ProjectDocument:
    """Complete solve-ready authored project independent of a filesystem path."""

    project: Project
    input_revision: int
    analysis_settings: AnalysisSettings
    analysis_input: RigidPlanarDefinition
    assessment_settings: AssessmentSettings = DEFAULT_ASSESSMENT_SETTINGS
    assessment_input: MetalJointAssessmentInput | None = None
    embedded_library_snapshots: tuple[EmbeddedAllowableSnapshot, ...] = ()
    legacy_import: LegacyNytSnapshot | None = None
    load_cases: tuple[LoadCaseDefinition, ...] = ()
    load_combinations: tuple[LoadCombinationDefinition, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.project, Project):
            raise InvalidProjectError("INVALID_PROJECT_TYPE", "project must be a Project.")
        if isinstance(self.input_revision, bool) or not isinstance(self.input_revision, int):
            raise InvalidProjectError(
                "INVALID_INPUT_REVISION",
                "input_revision must be an integer greater than or equal to zero.",
            )
        if self.input_revision < 0:
            raise InvalidProjectError(
                "INVALID_INPUT_REVISION",
                "input_revision must be greater than or equal to zero.",
            )
        if not isinstance(self.analysis_settings, AnalysisSettings):
            raise InvalidProjectError(
                "INVALID_ANALYSIS_SETTINGS_TYPE",
                "analysis_settings must be AnalysisSettings.",
            )
        if not isinstance(self.analysis_input, RigidPlanarDefinition):
            raise InvalidProjectError(
                "INVALID_ANALYSIS_INPUT_TYPE",
                "analysis_input must be a RigidPlanarDefinition.",
            )
        if not isinstance(self.assessment_settings, AssessmentSettings):
            raise InvalidProjectError(
                "INVALID_ASSESSMENT_SETTINGS_TYPE",
                "assessment_settings must be an AssessmentSettings.",
            )
        if self.assessment_input is not None and not isinstance(
            self.assessment_input, MetalJointAssessmentInput
        ):
            raise InvalidProjectError(
                "INVALID_ASSESSMENT_INPUT_TYPE",
                "assessment_input must be a MetalJointAssessmentInput or None.",
            )
        if not isinstance(self.embedded_library_snapshots, tuple):
            raise InvalidProjectError(
                "INVALID_EMBEDDED_SNAPSHOTS_TYPE",
                "embedded_library_snapshots must be a tuple of EmbeddedAllowableSnapshot.",
            )
        seen_snapshot_ids: set[str] = set()
        seen_allowable_ids: set[str] = set()
        for snapshot in self.embedded_library_snapshots:
            if not isinstance(snapshot, EmbeddedAllowableSnapshot):
                raise InvalidProjectError(
                    "INVALID_EMBEDDED_SNAPSHOTS_TYPE",
                    "each embedded_library_snapshots item must be an "
                    "EmbeddedAllowableSnapshot.",
                )
            if snapshot.snapshot_id in seen_snapshot_ids:
                raise InvalidAssessmentError(
                    "DUPLICATE_SNAPSHOT_ID",
                    f"snapshot_id {snapshot.snapshot_id!r} is duplicated; "
                    "snapshot identities must be unique in a project.",
                )
            seen_snapshot_ids.add(snapshot.snapshot_id)
            for allowable in snapshot.allowables:
                if allowable.allowable_id in seen_allowable_ids:
                    raise InvalidAssessmentError(
                        "DUPLICATE_ALLOWABLE_ID",
                        f"allowable_id {allowable.allowable_id!r} is duplicated "
                        "across embedded snapshots.",
                    )
                seen_allowable_ids.add(allowable.allowable_id)
        if self.legacy_import is not None and not isinstance(self.legacy_import, LegacyNytSnapshot):
            raise InvalidProjectError(
                "INVALID_LEGACY_IMPORT_TYPE",
                "legacy_import must be a LegacyNytSnapshot or None.",
            )
        _require_load_sets(self)


def _require_load_sets(document: ProjectDocument) -> None:
    """Ids are unique across cases and combinations. Terms name cases only.

    When any load case exists, the legacy ``analysis_input`` force lists must
    be empty. A document with no cases keeps those lists as the single load set.
    """

    if not isinstance(document.load_cases, tuple):
        raise InvalidProjectError(
            "INVALID_COLLECTION",
            "load_cases must be a tuple of LoadCaseDefinition.",
        )
    if not isinstance(document.load_combinations, tuple):
        raise InvalidProjectError(
            "INVALID_COLLECTION",
            "load_combinations must be a tuple of LoadCombinationDefinition.",
        )
    seen: set[str] = set()
    case_ids: set[str] = set()
    fastener_ids = {item.fastener_id for item in document.analysis_input.fasteners}
    assessment = document.assessment_input
    # The section or the load cases own its tension, never both: a value left
    # behind in the other place could silently replace the one the author sees.
    authored_sections = (
        {}
        if assessment is None
        else {
            item.layer_id: item.tension_load
            for item in assessment.net_sections
            if item.tension_source is NetSectionTensionSource.AUTHORED
        }
    )
    for case in document.load_cases:
        if not isinstance(case, LoadCaseDefinition):
            raise InvalidProjectError(
                "INVALID_COLLECTION_ITEM",
                "Every load_cases item must be a LoadCaseDefinition.",
            )
        if case.case_id in seen:
            raise InvalidProjectError(
                "DUPLICATE_LOAD_SET_ID",
                f"Load set id {case.case_id!r} is duplicated across load cases and combinations.",
            )
        seen.add(case.case_id)
        case_ids.add(case.case_id)
        for item in case.fastener_tensions:
            if item.fastener_id not in fastener_ids:
                raise InvalidProjectError(
                    "UNKNOWN_TENSION_FASTENER",
                    (
                        f"Load case {case.case_id!r} states a tension for "
                        f"{item.fastener_id!r}, which is not a fastener."
                    ),
                )
        for section in case.net_section_tensions:
            if section.layer_id not in authored_sections:
                raise InvalidProjectError(
                    "UNKNOWN_TENSION_LAYER",
                    (
                        f"Load case {case.case_id!r} states a net-section tension for "
                        f"{section.layer_id!r}, which has no net section with an "
                        "authored tension."
                    ),
                )
            if authored_sections[section.layer_id] is not None:
                raise InvalidProjectError(
                    "SECTION_TENSION_STATED_TWICE",
                    (
                        f"The net-section tension of layer {section.layer_id!r} is stated "
                        f"by the section and by load case {case.case_id!r}."
                    ),
                )
    for combination in document.load_combinations:
        if not isinstance(combination, LoadCombinationDefinition):
            raise InvalidProjectError(
                "INVALID_COLLECTION_ITEM",
                "Every load_combinations item must be a LoadCombinationDefinition.",
            )
        if combination.combination_id in seen:
            raise InvalidProjectError(
                "DUPLICATE_LOAD_SET_ID",
                (
                    f"Load set id {combination.combination_id!r} is duplicated "
                    "across load cases and combinations."
                ),
            )
        seen.add(combination.combination_id)
        for term in combination.terms:
            if term.case_id not in case_ids:
                raise InvalidProjectError(
                    "UNKNOWN_COMBINATION_CASE",
                    (
                        f"Combination {combination.combination_id!r} names "
                        f"{term.case_id!r}, which is not a load case. "
                        "Combinations cannot reference combinations."
                    ),
                )
    if document.load_cases and (
        document.analysis_input.forces or document.analysis_input.free_moments
    ):
        raise InvalidProjectError(
            "LOADS_OUTSIDE_LOAD_CASES",
            (
                "analysis_input.forces and analysis_input.free_moments must be empty "
                "when load_cases is non-empty."
            ),
        )
