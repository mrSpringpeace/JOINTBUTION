"""Immutable geometry records used by planar group methods."""

from jointbution.core.geometry.fastener_point import FastenerPoint, InvalidGeometryError
from jointbution.core.geometry.scalar_stiffness import (
    InvalidScalarStiffnessGroupError,
    ScalarStiffnessFastener,
)

__all__ = [
    "FastenerPoint",
    "InvalidGeometryError",
    "InvalidScalarStiffnessGroupError",
    "ScalarStiffnessFastener",
]
