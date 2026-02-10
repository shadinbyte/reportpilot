from dataclasses import asdict
from typing import Any

from reportpilot.features.reports.schemas import (
    PeriodStats,
    ReportDraft,
    ReportRequest,
    SectionDraft,
)


def _get(obj: object | None, name: str) -> Any:
    return None if obj is None else getattr(obj, name)


def _delta(current: float | None, previous: float | None) -> dict[str, Any]:
    # Missing data gives None everywhere, so the report shows "n/a" and never a fake zero
    if current is None or previous is None:
        return {"current": current, "previous": previous, "abs": None, "pct": None}
    change = current - previous
    # A previous value of zero has no meaningful percent change
    pct = None if previous == 0 else change / previous * 100
    return {"current": current, "previous": previous, "abs": change, "pct": pct}


def build_report(req: ReportRequest, cur: PeriodStats, prev: PeriodStats) -> ReportDraft:
    """Pure function: same input, same output. No database, no clock."""
    warnings: list[str] = []
    if req.in_progress:
        warnings.append("This month is still in progress, so numbers are partial.")
    for name in sorted(req.unavailable):
        warnings.append(f"Data unavailable for {name}. Related sections may be empty.")
    if cur.search is None and "gsc_daily" not in req.unavailable:
        warnings.append("No Search Console data found for this period.")

    cs, ps = cur.search, prev.search
    cg, pg = cur.site, prev.site
    comparison = {
        "clicks": _delta(_get(cs, "clicks"), _get(ps, "clicks")),
        "impressions": _delta(_get(cs, "impressions"), _get(ps, "impressions")),
        "ctr": _delta(_get(cs, "ctr"), _get(ps, "ctr")),
        "position": _delta(_get(cs, "position"), _get(ps, "position")),
        "sessions": _delta(_get(cg, "sessions"), _get(pg, "sessions")),
        "users": _delta(_get(cg, "users"), _get(pg, "users")),
        "pageviews": _delta(_get(cg, "pageviews"), _get(pg, "pageviews")),
    }
    summary = {
        "clicks": cs.clicks if cs else None,
        "impressions": cs.impressions if cs else None,
        "ctr": cs.ctr if cs else None,
        "position": cs.position if cs else None,
        "sessions": cg.sessions if cg else None,
        "users": cg.users if cg else None,
        "pageviews": cg.pageviews if cg else None,
    }
    # Section order is part of the contract, the renderer and the API rely on it
    sections = [
        SectionDraft(
            "overview",
            {
                "client_name": req.client_name,
                "month": req.month,
                "warnings": warnings,
                "summary": summary,
            },
        ),
        SectionDraft("comparison", {"rows": comparison}),
        SectionDraft("top_queries", {"items": [asdict(i) for i in cur.top_queries]}),
        SectionDraft("top_search_pages", {"items": [asdict(i) for i in cur.top_search_pages]}),
        SectionDraft("top_traffic_pages", {"items": [asdict(i) for i in cur.top_traffic_pages]}),
    ]
    status = "partial" if (req.unavailable or req.in_progress) else "complete"
    return ReportDraft(req.client_id, req.month, status, summary, sections)
