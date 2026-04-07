import smtplib
from email.message import EmailMessage
from typing import Any, Self

import pytest

from reportpilot.core.errors import DeliveryError
from reportpilot.features.delivery import DeliveryPayload
from reportpilot.features.delivery.channels.email import EmailChannel


class FakeSMTP:
    """Records what the channel does and can be told to fail."""

    instances: list[FakeSMTP] = []
    fail_login_with: Exception | None = None

    def __init__(self, host: str, port: int, timeout: float) -> None:
        self.host, self.port, self.timeout = host, port, timeout
        self.steps: list[str] = []
        self.login_args: tuple[str, str] | None = None
        self.sent: EmailMessage | None = None
        FakeSMTP.instances.append(self)

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_exc: object) -> None:
        return None

    def starttls(self, context: Any) -> None:
        self.steps.append("starttls")

    def login(self, user: str, password: str) -> None:
        if FakeSMTP.fail_login_with:
            raise FakeSMTP.fail_login_with
        self.steps.append("login")
        self.login_args = (user, password)

    def send_message(self, message: EmailMessage) -> None:
        self.steps.append("send")
        self.sent = message


@pytest.fixture(autouse=True)
def fake_smtp(monkeypatch: pytest.MonkeyPatch) -> None:
    FakeSMTP.instances = []
    FakeSMTP.fail_login_with = None
    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)


def make_payload(
    recipient: str | None = "owner@example.com", subject: str = "Report"
) -> DeliveryPayload:
    return DeliveryPayload(1, "acme", "2026-11", subject, "# plain text", "<p>rich</p>", recipient)


def make_channel(username: str | None = "user", password: str | None = "pw") -> EmailChannel:
    return EmailChannel("smtp.example.com", 587, "reports@example.com", username, password)


def test_smtp_error_text_never_leaks_into_the_error_message() -> None:
    FakeSMTP.fail_login_with = smtplib.SMTPAuthenticationError(535, b"bad password hunter2")
    with pytest.raises(DeliveryError) as info:
        make_channel(password="hunter2").send(make_payload())
    # Only the exception type is kept, server text may contain credentials
    assert "SMTPAuthenticationError" in str(info.value)
    assert "hunter2" not in str(info.value)
