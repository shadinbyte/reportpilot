from collections.abc import Callable

import pytest
from typer.testing import CliRunner

from reportpilot.bootstrap import Container
from reportpilot.cli import app
from reportpilot.features.pipeline import RunSummary
from reportpilot.features.sync import MetricsSource
from reportpilot.features.sync.sources.mock import MockSource

runner = CliRunner()
MakeContainer = Callable[..., Container]


def invoke(container: Container, *args: str) -> tuple[int, str]:
    result = runner.invoke(app, list(args), obj=container)
    return result.exit_code, result.output


def add_client(container: Container, name: str, *options: str) -> None:
    assert invoke(container, "client", "add", name, *options)[0] == 0


def test_run_all_exit_code_is_the_worst_result(
    make_container: MakeContainer, failing_gsc: MetricsSource, monkeypatch: pytest.MonkeyPatch
) -> None:
    container = make_container(sources=[MockSource(), failing_gsc])
    add_client(container, "Healthy", "--ga4-property-id", "7")
    add_client(container, "Broken", "--gsc-site-url", "sc-domain:b.com")
    add_client(container, "Crash", "--ga4-property-id", "8")
    real_run = container.pipeline.run

    def run(client: str, month: str) -> RunSummary:
        # A programming bug in one client, sorted between Broken and Healthy
        if client == "crash":
            raise RuntimeError("bug")
        return real_run(client, month)

    monkeypatch.setattr(container.pipeline, "run", run)
    # Broken has only GSC and it fails, so its run fails completely
    code, output = invoke(container, "run-all", "--month", "2025-11")
    assert code == 20
    # The crash must not stop the client that comes after it
    assert "Client healthy, month 2025-11" in output
    assert "report: id" in output
