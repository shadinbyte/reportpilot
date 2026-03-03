from collections.abc import Sequence

import structlog
from sqlalchemy.orm import Session, sessionmaker

from reportpilot.core.database import session_scope
from reportpilot.core.errors import DeliveryError
from reportpilot.features.delivery.models import Delivery
from reportpilot.features.delivery.ports import (
    DeliveryChannel,
    DeliveryPayload,
    DeliveryResult,
)

log = structlog.get_logger()


class DeliveryService:
    def __init__(
        self, session_factory: sessionmaker[Session], channels: Sequence[DeliveryChannel]
    ) -> None:
        self._sf = session_factory
        self._channels = list(channels)

    def deliver(self, payload: DeliveryPayload) -> list[DeliveryResult]:
        results: list[DeliveryResult] = []
        for channel in self._channels:
            try:
                result = channel.send(payload)
            except DeliveryError as exc:
                # One bad channel must not stop the others
                result = DeliveryResult(channel.name, "failed", error=str(exc))
                log.warning("delivery_failed", channel=channel.name, error=str(exc))
            results.append(result)
        # Record every outcome, including failures and skips, in one transaction
        with session_scope(self._sf) as s:
            s.add_all(
                Delivery(
                    client_id=payload.client_id,
                    month=payload.month,
                    channel=r.channel,
                    status=r.status,
                    target=r.target,
                    error=r.error,
                )
                for r in results
            )
        return results
