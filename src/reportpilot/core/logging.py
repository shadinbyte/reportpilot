import logging
import sys
from collections.abc import MutableMapping
from typing import Any

import structlog

_SENSITIVE_PARTS = ("password", "secret", "token", "authorization", "credential")


class _StderrLogger:
    """Writes to whatever sys.stderr is at call time, never to a stream captured earlier."""

    def msg(self, message: str) -> None:
        print(message, file=sys.stderr, flush=True)

    # structlog calls the method named after the log level, all of them print the same way
    log = debug = info = warn = warning = err = error = critical = fatal = msg
    exception = failure = msg


def _stderr_logger_factory(*_args: Any) -> _StderrLogger:
    return _StderrLogger()


def redact_secrets(
    _logger: object, _method: str, event_dict: MutableMapping[str, Any]
) -> MutableMapping[str, Any]:
    # A key that looks sensitive never reaches the log output, whatever its value is
    for key in list(event_dict):
        if any(part in key.lower() for part in _SENSITIVE_PARTS):
            event_dict[key] = "***"
    return event_dict


def configure_logging(level: str = "INFO", *, json_output: bool = False) -> None:
    numeric = logging.getLevelNamesMapping().get(level.upper(), logging.INFO)
    renderer: Any = (
        structlog.processors.JSONRenderer()
        if json_output
        else structlog.dev.ConsoleRenderer(colors=sys.stderr.isatty())
    )
    structlog.configure(
        processors=[
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            redact_secrets,
            renderer,
        ],
        wrapper_class=structlog.make_filtering_bound_logger(numeric),
        # stderr keeps stdout free for the actual command output
        logger_factory=_stderr_logger_factory,
        cache_logger_on_first_use=False,
    )
