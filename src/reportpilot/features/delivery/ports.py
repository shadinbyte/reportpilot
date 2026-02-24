from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True, slots=True)
class DeliveryPayload:
    client_id: int
    client_slug: str
    month: str
    subject: str
    markdown: str
    html: str
    recipient: str | None


@dataclass(frozen=True, slots=True)
class DeliveryResult:
    channel: str
    status: str  # sent, failed, skipped
    target: str | None = None
    error: str | None = None


class DeliveryChannel(Protocol):
    name: str

    def send(self, payload: DeliveryPayload) -> DeliveryResult: ...


__all__ = ["DeliveryChannel", "DeliveryPayload", "DeliveryResult"]
