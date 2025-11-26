class ReportPilotError(Exception):
    """Base class for all expected application errors."""


class ConfigError(ReportPilotError):
    """Configuration is missing or invalid."""


class InvalidInputError(ReportPilotError):
    """Caller supplied a bad value, such as a malformed month."""


class NotFoundError(ReportPilotError):
    """A requested record does not exist."""


class SourceError(ReportPilotError):
    """A failure while talking to an external data source."""


class TransientSourceError(SourceError):
    """Worth retrying: 429, 5xx, timeout, connection problem."""

    def __init__(self, message: str, retry_after: float | None = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


class PermanentSourceError(SourceError):
    """Not worth retrying: bad request, auth, permission, missing resource."""


class DeliveryError(ReportPilotError):
    """A report could not be delivered."""
