from datetime import datetime

from reportpilot.core.timeutil import parse_month, previous_month
from reportpilot.features.metrics import SearchItem, SearchTotals, SiteTotals
from reportpilot.features.reports import PeriodStats, ReportOut, ReportRequest
from reportpilot.features.reports.builder import build_report
from reportpilot.features.reports.rendering.renderer import render_report
from reportpilot.features.reports.schemas import ReportDraft, SectionOut

PERIOD = parse_month("2026-11")
HOSTILE_QUERY = "[win](javascript:alert(1)) <script>x</script> | *bold*"


def request(client_name: str = "Acme") -> ReportRequest:
    return ReportRequest(
        client_id=1,
        client_name=client_name,
        period=PERIOD,
        previous_period=previous_month(PERIOD),
        month="2026-11",
    )


def as_report_out(draft: ReportDraft) -> ReportOut:
    sections = [
        SectionOut(kind=s.kind, position=i, payload=s.payload) for i, s in enumerate(draft.sections)
    ]
    return ReportOut(
        id=1,
        client_id=draft.client_id,
        month=draft.month,
        status=draft.status,
        summary=draft.summary,
        generated_at=datetime(2026, 12, 1),
        sections=sections,
    )


def test_missing_previous_data_gives_no_change_not_zero() -> None:
    current = PeriodStats(SearchTotals(100, 1000, 0.1, 4.0), SiteTotals(70, 90, 200))
    draft = build_report(request(), current, PeriodStats(None, None))

    rows = draft.sections[1].payload["rows"]
    assert rows["clicks"] == {"current": 100, "previous": None, "abs": None, "pct": None}
    assert rows["users"]["pct"] is None
    markdown = render_report(as_report_out(draft)).markdown
    assert "| clicks | 100 | n/a | n/a |" in markdown


def test_rendered_report_is_safe_and_position_change_is_labelled() -> None:
    query = SearchItem(HOSTILE_QUERY, 10, 100, 0.1, 2.0)
    current = PeriodStats(SearchTotals(10, 100, 0.1, 3.0), None, top_queries=[query])
    previous = PeriodStats(SearchTotals(8, 100, 0.08, 5.0), None)
    draft = build_report(request("<b>Evil</b> Co"), current, previous)

    rendered = render_report(as_report_out(draft))

    assert "<script>" not in rendered.html
    assert "<b>Evil" not in rendered.html
    assert "<a " not in rendered.html
    assert "<em>" not in rendered.html
    # The pipe in the query must not split the row into extra cells
    query_row = next(line for line in rendered.markdown.splitlines() if "javascript" in line)
    assert query_row.count(" | ") == 4
    # Position fell from 5.0 to 3.0, which is better for SEO
    assert "-40.0% (improved)" in rendered.markdown
