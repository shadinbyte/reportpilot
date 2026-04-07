from doubles import QueryCounter
from sqlalchemy.orm import Session, sessionmaker

from reportpilot.core.database import session_scope
from reportpilot.features.clients import ClientOut
from reportpilot.features.reports.repository import ReportRepository
from reportpilot.features.reports.schemas import ReportDraft, SectionDraft


def add_reports(session_factory: sessionmaker[Session], client_id: int, count: int) -> None:
    sections = [SectionDraft(f"section{i}", {}) for i in range(5)]
    with session_scope(session_factory) as s:
        repo = ReportRepository(s)
        for n in range(count):
            repo.replace(ReportDraft(client_id, f"2025-{n + 1:02d}", "complete", {}, sections))


def queries_to_list(
    session_factory: sessionmaker[Session], counter: QueryCounter, client_id: int
) -> int:
    with session_scope(session_factory) as s, counter:
        reports = ReportRepository(s).list_for_client(client_id)
        # Touch every section, which is where a lazy load would fire
        assert all(len(r.sections) == 5 for r in reports)
    return counter.count


def test_fixed_query_count_does_not_grow_with_the_number_of_reports(
    session_factory: sessionmaker[Session], client: ClientOut, query_counter: QueryCounter
) -> None:
    add_reports(session_factory, client.id, 2)
    with_two = queries_to_list(session_factory, query_counter, client.id)
    add_reports(session_factory, client.id, 10)
    with_ten = queries_to_list(session_factory, query_counter, client.id)
    assert with_two == with_ten == 2
