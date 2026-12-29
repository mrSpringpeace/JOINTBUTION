"""Immutable analysis results. These records are derived, not user-editable."""

from jointbution.core.results.rigid_planar import (
    EquilibriumResiduals,
    FastenerForceResult,
    ReducedPlanarLoad,
    RigidPlanarGroupResult,
)
from jointbution.core.results.scalar_stiffness import (
    R1MatrixDiagnostics,
    RigidBodyDisplacement,
    ScalarStiffnessFastenerResult,
    ScalarStiffnessGroupResult,
)

__all__ = [
    "EquilibriumResiduals",
    "FastenerForceResult",
    "R1MatrixDiagnostics",
    "ReducedPlanarLoad",
    "RigidBodyDisplacement",
    "RigidPlanarGroupResult",
    "ScalarStiffnessFastenerResult",
    "ScalarStiffnessGroupResult",
]
