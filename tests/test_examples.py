"""The shipped examples: they match their generator and the numbers of their sources."""

from __future__ import annotations

import importlib.util
import math
import sys
from pathlib import Path
from types import ModuleType

import pytest

from jointbution.core import JointAssessment, JointEnvelope
from jointbution.examples import EXAMPLE_NAMES, load_example
from jointbution.i18n import translate
from jointbution.io import dumps_nytx
from jointbution.orchestration import assess_load_sets, solve_document, solve_load_sets
from jointbution.orchestration.load_cases import document_for_load_set

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES_DIR = ROOT / "src" / "jointbution" / "examples"
FORCES_ONLY = {"ecss_eccentric_group", "square_group_moment", "unequal_stiffness"}


def _builder() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "build_examples", ROOT / "tools" / "build_examples.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _forces(name: str) -> dict[str, tuple[float, float]]:
    run = solve_document(document_for_load_set(load_example(name), "LC1"))
    return {item.fastener_id: (item.qx_n, item.qy_n) for item in run.result.fasteners}


def _envelope(name: str) -> JointEnvelope:
    document = load_example(name)
    return assess_load_sets(document, solve_load_sets(document))


def _assessment(name: str) -> JointAssessment:
    assessment = _envelope(name).cases[0].assessment
    assert assessment is not None
    return assessment


def _reserve_factors(assessment: JointAssessment) -> dict[str, float]:
    factors: dict[str, float] = {}
    for item in assessment.fastener_shear:
        if item.governing_reserve_factor is not None:
            factors[item.check.check_id] = item.governing_reserve_factor
    for group in (
        assessment.member_bearing,
        assessment.edge_shear_out,
        assessment.net_section,
        assessment.fastener_tension,
        assessment.fastener_interaction,
        assessment.preloaded_bolts,
    ):
        for result in group:
            if result.reserve_factor is not None:
                factors[result.check.check_id] = result.reserve_factor
    return factors


def test_files_are_what_the_generator_writes() -> None:
    builders = _builder().BUILDERS
    assert tuple(builders) == EXAMPLE_NAMES
    assert {path.stem for path in EXAMPLES_DIR.glob("*.joint")} == set(EXAMPLE_NAMES)
    for name, build in builders.items():
        text = (EXAMPLES_DIR / f"{name}.joint").read_text(encoding="utf-8")
        assert text == dumps_nytx(build()), f"run tools/build_examples.py: {name}"


@pytest.mark.parametrize("name", EXAMPLE_NAMES)
def test_every_example_says_what_it_shows(name: str) -> None:
    project = load_example(name).project
    assert project.notes is not None
    assert project.name == translate("en", f"gui.example.{name}")
    assert translate("cs", f"gui.example.{name}") != project.name


def test_unknown_example_is_refused() -> None:
    with pytest.raises(ValueError):
        load_example("../secret")


def test_verdicts() -> None:
    verdicts = {
        name: [
            case.assessment.summary.verdict.value if case.assessment else case.error_code
            for case in _envelope(name).cases
        ]
        for name in EXAMPLE_NAMES
        if name not in FORCES_ONLY
    }
    assert verdicts == {
        "ecss_net_section": ["not_evaluated"],
        "ecss_preloaded_joint": ["fail"],
        "nasa_bracket_tension": ["pass"],
        "nasa_preloaded_m12": ["pass"],
        "mil_riveted_lap_joint": ["pass", "pass", "pass"],
        "fitting_load_cases": ["pass"] * 7,
        "double_shear_bolts": ["pass"],
        "overloaded_joint": ["fail"],
    }


def test_ecss_eccentric_group_reproduces_figure_9_29() -> None:
    forces = _forces("ecss_eccentric_group")
    direct = (20000.0 / 6.0, -10000.0 / 6.0)
    moment = {name: (fx - direct[0], fy - direct[1]) for name, (fx, fy) in forces.items()}
    for name in "bcde":
        assert math.hypot(*moment[name]) == pytest.approx(4134.0, abs=1.0)
    for name in "fg":
        assert math.hypot(*moment[name]) == pytest.approx(1452.0, abs=1.0)
    # Directions drawn in the figure: c right and down, e left and up.
    assert moment["c"][0] > 0.0 > moment["c"][1]
    assert moment["e"][0] < 0.0 < moment["e"][1]
    assert max(forces, key=lambda name: math.hypot(*forces[name])) == "c"
    assert forces["c"] == pytest.approx((7204.0, -3118.0), abs=0.5)


def test_ecss_net_section_reproduces_the_handbook_margin() -> None:
    result = _assessment("ecss_net_section").net_section[0]
    assert result.hole_area is not None and result.net_area is not None
    assert result.hole_area.convert_to("mm**2").value == pytest.approx(141.0, abs=0.5)
    assert result.net_area.convert_to("mm**2").value == pytest.approx(1109.0, abs=0.5)
    assert result.reserve_factor == pytest.approx(6.07, abs=0.03)


def test_ecss_preloaded_joint_reproduces_preload_bearing_stress_and_slip_verdict() -> None:
    assessment = _assessment("ecss_preloaded_joint")
    slip = next(
        item for item in assessment.preloaded_bolts if item.check.check_id == "joint_slip:F1"
    )
    assert slip.preload_max is not None and slip.preload_min is not None
    assert slip.preload_max.convert_to("N").value == pytest.approx(12129.0, abs=2.0)
    assert slip.preload_min.convert_to("N").value == pytest.approx(4848.0, abs=2.0)
    assert slip.check.evaluation.value == "fail"
    lower = next(item for item in assessment.member_bearing if item.layer_id == "L2")
    assert lower.fbru is not None
    assert lower.fbru.convert_to("MPa").value == pytest.approx(822.6, abs=0.1)
    assert assessment.summary.failed_check_ids == ("joint_slip:F1",)


def test_nasa_bracket_tension_follows_the_heel_line_formula() -> None:
    tensions = {
        item.fastener_id: item.tension.convert_to("N").value
        for item in _assessment("nasa_bracket_tension").fastener_tension
        if item.tension is not None
    }
    lever = {"F1": 0.0, "F3": 40.0, "F5": 80.0, "F8": 120.0}
    for name, arm in lever.items():
        assert tensions[name] == pytest.approx(4000.0 / 8.0 + 1200000.0 * arm / 44800.0)


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        (
            "nasa_preloaded_m12",
            {"joint_separation:F1": 20306.25 / 8000.0, "joint_slip:F1": 2030.625 / 1800.0},
        ),
        (
            "double_shear_bolts",
            {
                "fastener_shear:F1": math.pi * 36.0 * 540.0 / 15000.0,
                "member_bearing:F1:L2": 900.0 * 12.0 * 6.0 / 30000.0,
                "net_section_tension:L2": 0.9 * 620.0 * 216.0 / 60000.0,
            },
        ),
        (
            "overloaded_joint",
            {
                "member_bearing:F1:L1": 656.0 * 5.0 * 1.5 / 5500.0,
                "edge_shear_out:F1:L1": 2.0 * 5.5 * 1.5 * 250.0 / 5500.0,
            },
        ),
    ],
)
def test_hand_calculated_reserve_factors(name: str, expected: dict[str, float]) -> None:
    factors = _reserve_factors(_assessment(name))
    for check_id, value in expected.items():
        assert factors[check_id] == pytest.approx(value, rel=1e-9)


@pytest.mark.parametrize(
    ("name", "check_id", "value"),
    [
        ("mil_riveted_lap_joint", "fastener_shear:F8", 1.28),
        ("double_shear_bolts", "net_section_tension:L2", 2.01),
        ("overloaded_joint", "edge_shear_out:F1:L1", 0.75),
    ],
)
def test_least_reserve_factor_named_in_the_notes(name: str, check_id: str, value: float) -> None:
    factors: dict[str, float] = {}
    for case in _envelope(name).cases:
        assert case.assessment is not None
        for key, factor in _reserve_factors(case.assessment).items():
            factors[key] = min(factor, factors.get(key, math.inf))
    assert factors[check_id] == pytest.approx(min(factors.values()))
    assert factors[check_id] == pytest.approx(value, abs=0.005)


def test_textbook_force_distributions() -> None:
    share = 32000.0 / (4.0 * math.sqrt(2.0) * 20.0)
    for fx, fy in _forces("square_group_moment").values():
        assert math.hypot(fx, fy) == pytest.approx(share)
    # Counter-clockwise: the fastener at the upper right is pushed up and to the left.
    north_east = _forces("square_group_moment")["NE"]
    assert north_east[0] < 0.0 < north_east[1]
    stiff = _forces("unequal_stiffness")
    assert stiff["F1"] == pytest.approx((0.0, 2000.0), abs=1e-6)
    assert stiff["F2"] == pytest.approx((0.0, 6000.0), abs=1e-6)


def test_load_cases_add_up_and_the_envelope_names_the_governing_set() -> None:
    document = load_example("fitting_load_cases")
    run = solve_load_sets(document)
    forces = {
        entry.load_set_id: {
            item.fastener_id: (item.qx_n, item.qy_n)
            for item in entry.bundle.run.result.fasteners
        }
        for entry in run.entries
        if entry.bundle is not None
    }
    # Six equal bolts, x = -25 and 25, y = -40, 0 and 40: the sum of r squared is
    # 6*25**2 + 4*40**2 = 10150 mm2.
    assert forces["Pull"]["F2"] == pytest.approx((4000.0, 0.0))
    side = 9000.0 * 60.0 / 10150.0
    assert forces["Side"]["F2"] == pytest.approx((side * 40.0, 1500.0 + side * 25.0))
    twist = -300000.0 / 10150.0
    assert forces["Twist"]["F2"] == pytest.approx((twist * 40.0, twist * 25.0))
    factors = {
        "Pull + Side": {"Pull": 1.0, "Side": 1.0},
        "Pull - Side": {"Pull": 1.0, "Side": -1.0},
        "All": {"Pull": 1.0, "Side": 0.5, "Lift": 1.0, "Twist": 1.0},
    }
    for combination, terms in factors.items():
        for name, force in forces[combination].items():
            for axis in (0, 1):
                expected = sum(factor * forces[case][name][axis] for case, factor in terms.items())
                assert force[axis] == pytest.approx(expected, abs=1e-6)

    # Every load set is assessed alone; the envelope takes the lowest of them.
    envelope = assess_load_sets(document, run)
    lowest: dict[str, tuple[float, str]] = {}
    for case in envelope.cases:
        assert case.assessment is not None
        for check_id, factor in _reserve_factors(case.assessment).items():
            if check_id not in lowest or factor < lowest[check_id][0]:
                lowest[check_id] = (factor, case.load_set_id)
    assert lowest["fastener_shear:F2"][1] == "Pull + Side"
    assert lowest["fastener_shear:F6"][1] == "Pull - Side"
    shear = 540.0 * math.pi * 16.0
    force = math.hypot(*forces["Pull + Side"]["F2"])
    assert lowest["fastener_shear:F2"][0] == pytest.approx(shear / force)
    # Fz/6 plus the heel moment on the two far bolts of rows r = 40 and 80 mm.
    tension = 20000.0 / 6.0 + 2.0e6 * 80.0 / (2.0 * (40.0**2 + 80.0**2))
    assert tension == pytest.approx(13333.3, abs=0.1)
    # On equal factors the first load set stays, so Lift comes before All.
    assert lowest["fastener_tension:F6"] == (pytest.approx(900.0 * 36.6 / tension), "Lift")
    assert lowest["fastener_interaction:F5"] == (pytest.approx(2.34, abs=0.005), "All")
    rows = {row.check_id: row for row in envelope.rows}
    assert rows["fastener_interaction:F5"].governing_load_set_id == "All"
