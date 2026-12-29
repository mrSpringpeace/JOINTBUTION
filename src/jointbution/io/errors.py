"""Errors raised while mapping files and JSON onto domain objects."""


class NytxError(Exception):
    """Failure to read, write, or interpret a ``.nytx`` document."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(message)


class NytxJsonError(NytxError):
    """The file is not UTF-8 JSON."""


class InvalidEnvelopeError(NytxError):
    """The document is JSON but does not match the project envelope contract."""


class UnsupportedSchemaError(NytxError):
    """``schema_version`` is not the version this build can read."""


class InvalidTargetError(NytxError):
    """Refuse a save that would use the wrong suffix or overwrite ``.nyt``."""


class ResultJsonError(Exception):
    """Failure to read, write, or interpret a versioned result JSON document."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(message)


class ResultJsonDecodeError(ResultJsonError):
    """The result document is unavailable or not valid UTF-8 JSON."""


class InvalidResultEnvelopeError(ResultJsonError):
    """The JSON value does not match the result schema contract."""


class UnsupportedResultSchemaError(ResultJsonError):
    """The result schema version is not supported by this build."""


class InvalidResultTargetError(ResultJsonError):
    """The result target path is not an allowed standalone JSON file."""


class ResultHashMismatchError(ResultJsonError):
    """The stored result payload does not match its integrity hash."""


class LegacyNytError(Exception):
    """Failure to decode, parse, or convert a legacy ``.nyt`` document."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        line: int | None = None,
        field: str | None = None,
    ) -> None:
        self.code = code
        self.line = line
        self.field = field
        super().__init__(message)


class LegacyNytBomError(LegacyNytError):
    """The payload starts with a UTF-8 byte-order mark."""


class LegacyNytNulError(LegacyNytError):
    """The payload contains a NUL byte."""


class LegacyNytSizeError(LegacyNytError):
    """The payload exceeds the allowed size."""


class LegacyNytDecodeError(LegacyNytError):
    """The encoding is unsupported or the bytes are not valid in that encoding."""


class LegacyNytSuffixError(LegacyNytError):
    """A path loader received a suffix other than ``.nyt``."""


class LegacyNytParseError(LegacyNytError):
    """Decoded text does not match the bounded legacy grammar."""


class LegacyNytConversionError(LegacyNytError):
    """A parsed snapshot cannot be converted into a solve-ready project."""
