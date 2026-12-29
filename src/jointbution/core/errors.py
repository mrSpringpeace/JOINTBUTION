"""Loud domain errors. Missing data is never replaced by a silent default."""


class DomainError(Exception):
    """Contract violation inside the immutable domain layer."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(message)


class InvalidQuantityError(DomainError):
    """A physical quantity is incomplete, non-finite, or dimensionally invalid."""


class InvalidProjectError(DomainError):
    """Project identity or analysis settings violate the domain contract."""


class InvalidAssessmentError(DomainError):
    """An assessment source, allowable, topology, snapshot, check or summary is invalid."""
