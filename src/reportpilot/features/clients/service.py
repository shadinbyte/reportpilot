import re

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from reportpilot.core.database import session_scope
from reportpilot.core.errors import InvalidInputError, NotFoundError
from reportpilot.features.clients.models import Client
from reportpilot.features.clients.repository import ClientRepository
from reportpilot.features.clients.schemas import ClientCreate, ClientOut


def slugify(name: str) -> str:
    # Anything outside [a-z0-9] becomes a dash, so a slug is always safe in a file path
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    if not slug:
        raise InvalidInputError("client name must contain letters or digits")
    return slug


class ClientService:
    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._sf = session_factory

    def create(self, data: ClientCreate) -> ClientOut:
        try:
            with session_scope(self._sf) as s:
                client = ClientRepository(s).add(
                    Client(slug=slugify(data.name), **data.model_dump())
                )
                return ClientOut.model_validate(client)
        except IntegrityError as exc:
            # Name and slug are both unique, so a clash means the client already exists
            raise InvalidInputError(f"client {data.name!r} already exists") from exc

    def resolve(self, ref: str) -> ClientOut:
        # ref is a numeric id or a slug
        with session_scope(self._sf) as s:
            repo = ClientRepository(s)
            client = repo.get(int(ref)) if ref.isdigit() else repo.get_by_slug(ref)
            if client is None:
                raise NotFoundError(f"client {ref!r} not found")
            return ClientOut.model_validate(client)

    def list_all(self) -> list[ClientOut]:
        with session_scope(self._sf) as s:
            return [ClientOut.model_validate(c) for c in ClientRepository(s).list_all()]
