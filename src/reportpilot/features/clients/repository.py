from sqlalchemy import select
from sqlalchemy.orm import Session

from reportpilot.features.clients.models import Client


class ClientRepository:
    def __init__(self, session: Session) -> None:
        self._s = session

    def add(self, client: Client) -> Client:
        self._s.add(client)
        # Flush now so a duplicate name or slug fails here, not at commit time
        self._s.flush()
        return client

    def get(self, client_id: int) -> Client | None:
        return self._s.get(Client, client_id)

    def get_by_slug(self, slug: str) -> Client | None:
        return self._s.scalars(select(Client).where(Client.slug == slug)).first()

    def list_all(self) -> list[Client]:
        return list(self._s.scalars(select(Client).order_by(Client.name)))
