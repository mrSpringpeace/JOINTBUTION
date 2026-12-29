"""Pure planar-group physics. No I/O, GUI, or method plugin registry."""

from jointbution.core.physics.r0 import (
    R0_METHOD_ID,
    R0_METHOD_REVISION,
    InvalidRigidGroupError,
    LoadedMechanismError,
    RigidPlanarGroupInput,
    solve_rigid_planar_group,
)
from jointbution.core.physics.r1 import (
    R1_CONDITION_WARNING_LIMIT,
    R1_METHOD_ID,
    R1_METHOD_REVISION,
    R1LoadedMechanismError,
    R1NumericalError,
    ScalarStiffnessGroupInput,
    solve_scalar_stiffness_group,
)

__all__ = [
    "R0_METHOD_ID",
    "R0_METHOD_REVISION",
    "R1_CONDITION_WARNING_LIMIT",
    "R1_METHOD_ID",
    "R1_METHOD_REVISION",
    "InvalidRigidGroupError",
    "LoadedMechanismError",
    "R1LoadedMechanismError",
    "R1NumericalError",
    "RigidPlanarGroupInput",
    "ScalarStiffnessGroupInput",
    "solve_rigid_planar_group",
    "solve_scalar_stiffness_group",
]
