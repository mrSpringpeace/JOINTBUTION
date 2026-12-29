"""Example projects shipped with the application.

``tools/build_examples.py`` writes the files. The notes of each project say where
its numbers come from. The files are read-only input: an example is opened as a
new project without a path, so saving asks for a file.
"""

from __future__ import annotations

from importlib import resources

from jointbution.core import ProjectDocument
from jointbution.io import PROJECT_SUFFIX, loads_nytx

# Menu order: worked examples of public sources first, then made-up ones.
EXAMPLE_NAMES = (
    "ecss_eccentric_group",
    "ecss_net_section",
    "ecss_preloaded_joint",
    "nasa_bracket_tension",
    "nasa_preloaded_m12",
    "mil_riveted_lap_joint",
    "fitting_load_cases",
    "double_shear_bolts",
    "square_group_moment",
    "unequal_stiffness",
    "overloaded_joint",
)


def load_example(name: str) -> ProjectDocument:
    """Read one packaged example. An unknown name is a programming error."""

    if name not in EXAMPLE_NAMES:
        raise ValueError(f"Unknown example: {name}")
    file = resources.files("jointbution.examples").joinpath(f"{name}{PROJECT_SUFFIX}")
    return loads_nytx(file.read_text(encoding="utf-8"))
