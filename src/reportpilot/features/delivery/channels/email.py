import smtplib
import ssl
from email.message import EmailMessage

from reportpilot.core.errors import DeliveryError
from reportpilot.features.delivery.ports import DeliveryPayload, DeliveryResult


class EmailChannel:
    name = "email"

    def __init__(
        self,
        host: str,
        port: int,
        sender: str,
        username: str | None,
        password: str | None,
        *,
        timeout_s: float = 30.0,
    ) -> None:
        self._host, self._port, self._sender = host, port, sender
        self._username, self._password = username, password
        self._timeout_s = timeout_s

    def send(self, payload: DeliveryPayload) -> DeliveryResult:
        # No recipient is a normal situation, not a failure
        if not payload.recipient:
            return DeliveryResult(self.name, "skipped")
        try:
            message = EmailMessage()
            message["Subject"] = payload.subject
            message["From"] = self._sender
            message["To"] = payload.recipient
            # Plain text first, HTML as the alternative that capable clients prefer
            message.set_content(payload.markdown)
            message.add_alternative(payload.html, subtype="html")
            with smtplib.SMTP(self._host, self._port, timeout=self._timeout_s) as smtp:
                smtp.starttls(context=ssl.create_default_context())
                if self._username and self._password:
                    smtp.login(self._username, self._password)
                smtp.send_message(message)
        except (smtplib.SMTPException, OSError, ValueError) as exc:
            # SMTP error text can contain credentials or server details, so keep only the type
            raise DeliveryError(f"email delivery failed: {type(exc).__name__}") from exc
        return DeliveryResult(self.name, "sent", target=payload.recipient)
