import json
from datetime import date, timedelta
from pathlib import Path
from typing import Annotated, cast

import typer
from pydantic import ValidationError

from reportpilot.bootstrap import Container, build_container
from reportpilot.core.config import get_settings
from reportpilot.core.errors import NotFoundError, ReportPilotError
from reportpilot.core.logging import configure_logging
from reportpilot.core.timeutil import DateRange
from reportpilot.features.clients import ClientCreate, slugify
from reportpilot.features.pipeline import (
    ExitCode,
    RunSummary,
    previous_month_label,
    run_all_for_previous_month,
    start_blocking_scheduler,
)
from reportpilot.features.sync import SyncResult, SyncTarget

app = typer.Typer(help="Automated monthly SEO reports.", no_args_is_help=True)
client_app = typer.Typer(help="Manage clients.", no_args_is_help=True)
app.add_typer(client_app, name="client")

# Typer exits with 2 for usage errors, bad input uses the same code
USAGE_ERROR = 2


def _container(ctx: typer.Context) -> Container:
    # Tests pass a ready container through ctx.obj, real runs build one from the environment
    if ctx.obj is None:
        settings = get_settings()
        configure_logging(settings.log_level)
        try:
            ctx.obj = build_container(settings)
            # Close the database when the command ends, which also checkpoints the WAL file
            ctx.call_on_close(ctx.obj.engine.dispose)
        except ReportPilotError as exc:
            # For example a missing or invalid Google key, which CI must report clearly
            typer.echo(f"error: {exc}", err=True)
            raise typer.Exit(int(ExitCode.FAILED)) from exc
    return cast(Container, ctx.obj)


def _print_sync(result: SyncResult) -> None:
    for r in result.results:
        detail = (
            f" ({r.rows} rows)" if r.status == "success" else f" ({r.error})" if r.error else ""
        )
        typer.echo(f"  sync {r.dataset.value}: {r.status}{detail}")


def _print_summary(summary: RunSummary) -> None:
    typer.echo(f"Client {summary.client}, month {summary.month}")
    if summary.sync:
        _print_sync(summary.sync)
    if summary.report_id is not None:
        typer.echo(f"  report: id {summary.report_id}")
    for d in summary.deliveries:
        where = f" -> {d.target}" if d.target else ""
        typer.echo(f"  delivery {d.channel}: {d.status}{where}")
    for warning in summary.warnings:
        typer.echo(f"  warning: {warning}")
    if summary.error:
        typer.echo(f"  error: {summary.error}", err=True)


@app.command()
def run(
    ctx: typer.Context,
    client: Annotated[str, typer.Option("--client", help="Client id or slug.")],
    month: Annotated[str, typer.Option("--month", help="Month as YYYY-MM.")],
) -> None:
    """Run the full pipeline: sync, report, deliver."""
    summary = _container(ctx).pipeline.run(client, month)
    _print_summary(summary)
    raise typer.Exit(int(summary.exit_code))


@app.command("run-all")
def run_all(
    ctx: typer.Context,
    month: Annotated[
        str | None, typer.Option("--month", help="Month as YYYY-MM. Default: last month.")
    ] = None,
) -> None:
    """Run the pipeline for every client. The exit code is the worst of all runs."""
    container = _container(ctx)
    target_month = month or previous_month_label()
    clients = container.clients.list_all()
    if not clients:
        typer.echo("no clients configured")
        raise typer.Exit(int(ExitCode.OK))
    worst = ExitCode.OK
    for record in clients:
        summary = container.pipeline.run_isolated(record.slug, target_month)
        _print_summary(summary)
        # 0 < 10 < 20, so max() picks the most serious outcome
        worst = max(worst, summary.exit_code)
    raise typer.Exit(int(worst))


@app.command()
def sync(
    ctx: typer.Context,
    client: Annotated[str, typer.Option("--client", help="Client id or slug.")],
    days: Annotated[
        int | None, typer.Option("--days", min=1, max=90, help="Trailing days to sync.")
    ] = None,
) -> None:
    """Sync only, for the last N days up to yesterday."""
    container = _container(ctx)
    n = days or container.settings.sync_window_days
    yesterday = date.today() - timedelta(days=1)
    window = DateRange(yesterday - timedelta(days=n - 1), yesterday)
    try:
        record = container.clients.resolve(client)
    except ReportPilotError as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(int(ExitCode.FAILED)) from exc
    result = container.sync.sync(
        SyncTarget(record.id, record.gsc_site_url, record.ga4_property_id), window
    )
    _print_sync(result)
    applicable = [r for r in result.results if r.status != "skipped"]
    if applicable and not result.succeeded:
        raise typer.Exit(int(ExitCode.FAILED))
    raise typer.Exit(int(ExitCode.PARTIAL) if result.failed else int(ExitCode.OK))


@app.command()
def schedule(ctx: typer.Context) -> None:
    """Self-host option: run every client for last month, monthly on day 2 at 06:00 UTC."""
    container = _container(ctx)
    start_blocking_scheduler(
        lambda: run_all_for_previous_month(container.clients, container.pipeline)
    )


@client_app.command("add")
def client_add(
    ctx: typer.Context,
    name: Annotated[str, typer.Argument(help="Client display name.")],
    gsc_site_url: Annotated[str | None, typer.Option("--gsc-site-url")] = None,
    ga4_property_id: Annotated[str | None, typer.Option("--ga4-property-id")] = None,
    report_email: Annotated[str | None, typer.Option("--report-email")] = None,
) -> None:
    """Create a client."""
    container = _container(ctx)
    try:
        data = ClientCreate(
            name=name,
            gsc_site_url=gsc_site_url,
            ga4_property_id=ga4_property_id,
            report_email=report_email,
        )
        created = container.clients.create(data)
    except ValidationError as exc:
        first = exc.errors()[0]
        typer.echo(f"error: {first['loc'][0]}: {first['msg']}", err=True)
        raise typer.Exit(USAGE_ERROR) from exc
    except ReportPilotError as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(USAGE_ERROR) from exc
    typer.echo(f"created client {created.id} ({created.slug})")


@client_app.command("list")
def client_list(ctx: typer.Context) -> None:
    """List clients."""
    for c in _container(ctx).clients.list_all():
        typer.echo(f"{c.id}\t{c.slug}\t{c.name}")


@client_app.command("import")
def client_import(
    ctx: typer.Context,
    path: Annotated[Path, typer.Argument(exists=True, dir_okay=False, readable=True)],
) -> None:
    """Create clients from a JSON list. Clients that already exist are skipped."""
    container = _container(ctx)
    try:
        items = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(items, list):
            raise ValueError("the file must contain a JSON list of clients")
        parsed = [ClientCreate.model_validate(item) for item in items]
        # Check every slug before writing anything, so a bad name cannot leave a half import
        slugs = [slugify(data.name) for data in parsed]
    except (ValueError, ReportPilotError) as exc:
        # ValidationError is a ValueError, so this covers bad JSON, bad fields and bad names
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(USAGE_ERROR) from exc
    for data, slug in zip(parsed, slugs, strict=True):
        try:
            container.clients.resolve(slug)
        except NotFoundError:
            created = container.clients.create(data)
            typer.echo(f"created {created.slug}")
        else:
            typer.echo(f"skipped {slug} (already exists)")
