from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from reportpilot import __version__
from reportpilot.bootstrap import Container, build_container
from reportpilot.core.config import get_settings
from reportpilot.core.errors import NotFoundError
from reportpilot.core.logging import configure_logging
from reportpilot.features.clients import ClientOut
from reportpilot.features.pipeline import RunSummary
from reportpilot.features.reports import RenderedReport, ReportOut


class RunRequest(BaseModel):
    client: str = Field(min_length=1, description="Client id or slug")
    month: str = Field(min_length=1, description="Month as YYYY-MM")


class DatasetOut(BaseModel):
    dataset: str
    status: str
    rows: int
    error: str | None


class DeliveryOut(BaseModel):
    channel: str
    status: str
    error: str | None


class RunOut(BaseModel):
    client: str
    month: str
    report_id: int | None
    exit_code: int
    datasets: list[DatasetOut]
    deliveries: list[DeliveryOut]
    warnings: list[str]


def _run_out(summary: RunSummary) -> RunOut:
    results = summary.sync.results if summary.sync else []
    return RunOut(
        client=summary.client,
        month=summary.month,
        report_id=summary.report_id,
        exit_code=int(summary.exit_code),
        datasets=[
            DatasetOut(dataset=r.dataset.value, status=r.status, rows=r.rows, error=r.error)
            for r in results
        ],
        # The file path is deliberately left out, it is server internal information
        deliveries=[
            DeliveryOut(channel=d.channel, status=d.status, error=d.error)
            for d in summary.deliveries
        ],
        warnings=summary.warnings,
    )


def create_app(container: Container) -> FastAPI:
    app = FastAPI(title="ReportPilot", version=__version__)
    app.state.container = container

    def get_container(request: Request) -> Container:
        return request.app.state.container  # type: ignore[no-any-return]

    def get_session(c: Annotated[Container, Depends(get_container)]) -> Iterator[Session]:
        # One session per request, always closed afterwards
        session = c.session_factory()
        try:
            yield session
        finally:
            session.close()

    @app.exception_handler(NotFoundError)
    async def not_found_handler(_request: Request, exc: NotFoundError) -> JSONResponse:
        return JSONResponse(status_code=404, content={"detail": str(exc)})

    @app.get("/health")
    def health(session: Annotated[Session, Depends(get_session)]) -> dict[str, str]:
        # A real query, so a broken database shows up here as a 500
        session.execute(text("SELECT 1"))
        return {"status": "ok"}

    @app.get("/clients")
    def list_clients(c: Annotated[Container, Depends(get_container)]) -> list[ClientOut]:
        return c.clients.list_all()

    @app.get("/clients/{client_id}/reports")
    def list_reports(
        client_id: int, c: Annotated[Container, Depends(get_container)]
    ) -> list[ReportOut]:
        c.clients.resolve(str(client_id))  # raises NotFoundError for an unknown client
        return c.reports.list_for_client(client_id)

    @app.get("/reports/{report_id}")
    def get_report(report_id: int, c: Annotated[Container, Depends(get_container)]) -> ReportOut:
        return c.reports.get(report_id)

    @app.get("/reports/{report_id}/render")
    def render_report(
        report_id: int, c: Annotated[Container, Depends(get_container)]
    ) -> RenderedReport:
        return c.reports.render(report_id)

    @app.post("/runs")
    def create_run(body: RunRequest, c: Annotated[Container, Depends(get_container)]) -> RunOut:
        summary = c.pipeline.run(body.client, body.month)
        # No report means the run itself failed, the reason is in the summary
        if summary.report_id is None:
            raise HTTPException(status_code=400, detail=summary.error or "run failed")
        return _run_out(summary)

    return app


def create_default_app() -> FastAPI:
    # Factory for uvicorn: uvicorn reportpilot.main:create_default_app --factory
    settings = get_settings()
    configure_logging(settings.log_level)
    return create_app(build_container(settings))
