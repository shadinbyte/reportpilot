from collections.abc import Callable
from datetime import date

from sqlalchemy import func, select

from reportpilot.bootstrap import Container
from reportpilot.core.database import session_scope
from reportpilot.features.clients import ClientCreate
from reportpilot.features.pipeline import ExitCode, PipelineService
from reportpilot.features.reports.models import Report
from reportpilot.features.sync import MetricsSource

# Any day after November 2026, so the report month is complete
TODAY = date(2026, 12, 5)

MakeContainer = Callable[..., Container]
PipelineFor = Callable[[Container, date], PipelineService]


def report_count(container: Container) -> int:
    with session_scope(container.session_factory) as s:
        return s.scalar(select(func.count()).select_from(Report)) or 0


def test_happy_path_syncs_reports_and_delivers(
    make_container: MakeContainer, pipeline_for: PipelineFor, demo_client_data: ClientCreate
) -> None:
    container = make_container()
    container.clients.create(demo_client_data)
    summary = pipeline_for(container, TODAY).run("demo-client", "2026-11")
    assert summary.exit_code is ExitCode.OK
    assert summary.error is None
    assert summary.report_id is not None
    assert summary.sync is not None
    assert [r.status for r in summary.sync.results] == ["success"] * 3
    assert [(d.channel, d.status) for d in summary.deliveries] == [("file", "sent")]
    assert (container.settings.output_dir / "demo-client" / "2026-11.md").is_file()


def test_every_dataset_failing_means_no_report(
    make_container: MakeContainer,
    pipeline_for: PipelineFor,
    demo_client_data: ClientCreate,
    failing_gsc: MetricsSource,
) -> None:
    # Only GSC is applicable here, because the client has no GA4 property
    container = make_container(sources=[failing_gsc])
    container.clients.create(ClientCreate(name="Only Gsc", gsc_site_url="sc-domain:x.com"))
    summary = pipeline_for(container, TODAY).run("only-gsc", "2026-11")
    assert summary.exit_code is ExitCode.FAILED
    assert summary.error == "every dataset failed to sync"
    assert report_count(container) == 0
    assert summary.deliveries == []
