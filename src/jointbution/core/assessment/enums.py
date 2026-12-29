"""Closed enumerations for metal strength-assessment state and allowables."""

from enum import StrEnum


class AssessmentCheckKind(StrEnum):
    """First check families for rivets, studs and bolts in metal members.

    These names identify the intended mechanism. They are not proof that a
    sourced production equation or allowable exists for a given joint.
    """

    FASTENER_SHEAR = "fastener_shear"
    MEMBER_BEARING = "member_bearing"
    NET_SECTION_TENSION = "net_section_tension"
    EDGE_SHEAR_OUT = "edge_shear_out"
    FASTENER_TENSION = "fastener_tension"
    FASTENER_INTERACTION = "fastener_interaction"
    JOINT_SEPARATION = "joint_separation"
    JOINT_SLIP = "joint_slip"
    BOLT_YIELD = "bolt_yield"
    UNDER_HEAD_CRUSHING = "under_head_crushing"
    BOLT_TIGHTENING = "bolt_tightening"


class AssessmentApplicability(StrEnum):
    """Whether a check belongs on the required set for this configuration."""

    APPLICABLE = "applicable"
    NOT_APPLICABLE = "not_applicable"
    OUT_OF_SCOPE = "out_of_scope"
    UNDETERMINED = "undetermined"


class AssessmentEvaluation(StrEnum):
    """Outcome of one check. Citations never turn silence into pass."""

    NOT_EVALUATED = "not_evaluated"
    PASS = "pass"
    FAIL = "fail"


class AssessmentCompleteness(StrEnum):
    """Whether every required check was resolved. Independent of verdict."""

    COMPLETE = "complete"
    INCOMPLETE = "incomplete"


class AssessmentVerdict(StrEnum):
    """Required-set verdict. Incomplete required work is never pass."""

    PASS = "pass"
    FAIL = "fail"
    NOT_EVALUATED = "not_evaluated"
    NOT_APPLICABLE = "not_applicable"


class AllowableProperty(StrEnum):
    """Named strength properties stored as claims, not a material library."""

    FTY = "Fty"
    FTU = "Ftu"
    FCY = "Fcy"
    FSU = "Fsu"
    FBRY = "Fbry"
    FBRU = "Fbru"
    SYSTEM_CAPACITY = "system_capacity"
    TENSION_CAPACITY = "fastener_tension_capacity"


class AllowableBasis(StrEnum):
    """Yield, ultimate or whole-system capacity. Must match the property."""

    YIELD = "yield"
    ULTIMATE = "ultimate"
    SYSTEM = "system"


class StatisticalBasis(StrEnum):
    """Statistical basis of a material allowable claim. Not a quality grade."""

    A_BASIS = "a_basis"
    B_BASIS = "b_basis"
    S_BASIS = "s_basis"


class JointConfiguration(StrEnum):
    """Shear configuration a configuration-specific claim was established for."""

    SINGLE_SHEAR = "single_shear"
    SYMMETRIC_DOUBLE_SHEAR = "symmetric_double_shear"


class AllowableBasisMode(StrEnum):
    """Project policy for statistical basis during allowable matching."""

    SINGLE_VALUE = "single_value"
    STATISTICAL_BASIS = "statistical_basis"


class AssessmentCheckSet(StrEnum):
    """Which required-check family the project asks for. Exactly one is stored.

    ``public_nasa_mil`` is NASA-STD-5020B fastener shear plus member bearing
    of every stack layer at every fastener. It also requires edge shear-out
    of every fastener and layer and net-section tension of every layer.
    Owner decisions of 2026-10-26 and 2026-10-27. The project file names the
    set, so another set can be added without a silent change of meaning.
    """

    PUBLIC_NASA_MIL = "public_nasa_mil"


class AllowableSubjectKind(StrEnum):
    """Subject a match request names. One stack layer or one fastener."""

    MEMBER_LAYER = "member_layer"
    FASTENER = "fastener"


class AllowableMatchStatus(StrEnum):
    """How many claims fit. More than one is never resolved by the value."""

    MATCHED = "matched"
    AMBIGUOUS = "ambiguous"
    NO_MATCH = "no_match"
    MISSING_PROJECT_INPUT = "missing_project_input"


class AllowableRejectionReason(StrEnum):
    """Why one candidate does not fit. Declaration order is the report order."""

    QUALIFIER_MISMATCH = "qualifier_mismatch"
    QUALIFIER_UNSPECIFIED = "qualifier_unspecified"
    QUALIFIER_NOT_APPLICABLE_TO_SUBJECT = "qualifier_not_applicable_to_subject"
    THICKNESS_OUT_OF_RANGE = "thickness_out_of_range"
    DIAMETER_OUT_OF_RANGE = "diameter_out_of_range"
    MISSING_DESIGN_TEMPERATURE = "missing_design_temperature"
    TEMPERATURE_OUT_OF_RANGE = "temperature_out_of_range"
    JOINT_CONFIGURATION_UNDETERMINED = "joint_configuration_undetermined"
    JOINT_CONFIGURATION_MISMATCH = "joint_configuration_mismatch"
    STATISTICAL_BASIS_MISMATCH = "statistical_basis_mismatch"


class JointConfigurationGap(StrEnum):
    """Why the stack does not determine a supported joint configuration."""

    UNSUPPORTED_LAYER_COUNT = "unsupported_layer_count"
    ASYMMETRIC_OUTER_LAYERS = "asymmetric_outer_layers"
    MIDDLE_LAYER_SHARES_OUTER_MEMBER = "middle_layer_shares_outer_member"


class ShearOutLengthRule(StrEnum):
    """How shear-out length ``a_l`` is taken from edge distance.

    Owner decision of 2026-10-27. ECSS-E-HB-32-23A Rev.1 §9.3.5. This
    enumeration stores the project-wide choice. It does not compute ``a_l``.
    """

    EDGE_MINUS_RADIUS = "edge_minus_radius"  # a_l = e - D/2
    FORTY_DEGREE = "forty_degree"  # a_l = e - (D/2)*cos 40 deg


class NetSectionGeometry(StrEnum):
    """How net-section area is described for one stack layer.

    Owner decision of 2026-10-27. ECSS-E-HB-32-23A Rev.1 §9.3.3. This
    enumeration stores the author's geometry mode. It does not search
    paths or compute ``A_net``.
    """

    STRAIGHT_ROW = "straight_row"
    STAGGERED_PATHS = "staggered_paths"
    AUTHORED_NET_AREA = "authored_net_area"


class NetSectionTensionSource(StrEnum):
    """Where the net-section tension force for one layer comes from.

    Owner decision of 2026-10-27. ECSS-E-HB-32-23A Rev.1 §9.3.3. This
    enumeration stores the author's choice. It does not sum fastener loads.
    """

    FASTENER_LOAD_SUM = "fastener_load_sum"
    AUTHORED = "authored"


class NetSectionReductionSource(StrEnum):
    """How ``K_R`` is obtained for net-section tension.

    Owner decision of 2026-10-27. The four curves are ECSS-E-HB-32-23A
    Rev.1 Figure 9-16. This enumeration stores the author's choice. It
    does not look up ``K_R``.
    """

    ECSS_CURVE_1 = "ecss_fig_9_16_curve_1"  # Al-Cu naturally aged sheet and plate
    ECSS_CURVE_2 = "ecss_fig_9_16_curve_2"  # Al-Cu / Al-Zn artificially aged sheet and plate
    ECSS_CURVE_3 = "ecss_fig_9_16_curve_3"  # Al-Cu naturally aged extruded bar
    ECSS_CURVE_4 = "ecss_fig_9_16_curve_4"  # Al-Cu artificially aged extruded bar
    AUTHORED = "authored"
