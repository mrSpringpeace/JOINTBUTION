"""Named orchestration failures shared by method-specific freeze/bind paths."""

from jointbution.core.errors import DomainError


class UnsupportedMethodError(DomainError):
    """The document method ID/revision pair is not a supported dispatcher target."""


class ResultIdentityError(DomainError):
    """A derived result cannot be bound to the supplied frozen request."""
