import random
from collections.abc import Sequence
from datetime import timedelta
from itertools import product

from reportpilot.core.timeutil import DateRange
from reportpilot.features.metrics import Ga4PageRow, Ga4TotalsRow, GscRow
from reportpilot.features.sync.ports import Dataset, Page, Row, SyncTarget

_TERMS = ["seo audit", "keyword research", "link building", "technical seo", "local seo"]
_MODIFIERS = ["", "tool", "guide", "checklist", "tips", "for beginners"]
# A fixed pool, so the same queries repeat across days and aggregates are meaningful
_QUERIES = [f"{t} {m}".strip() for t, m in product(_TERMS, _MODIFIERS)]
_PATHS = ["/", "/blog/seo-audit", "/blog/keywords", "/blog/links", "/services", "/pricing"]
_USERS_PER_SESSION = 0.72


def _base_url(site_url: str | None) -> str:
    # "sc-domain:example.com" is a GSC domain property, everything else is a URL prefix
    site = site_url or "https://example.com"
    if site.startswith("sc-domain:"):
        return "https://" + site.removeprefix("sc-domain:")
    return site.rstrip("/")


class MockSource:
    datasets = frozenset(Dataset)

    def __init__(self, *, page_size: int = 1000, queries_per_day: int = 12) -> None:
        if page_size < 1:
            raise ValueError("page_size must be at least 1")
        if not 1 <= queries_per_day <= len(_QUERIES):
            raise ValueError(f"queries_per_day must be 1..{len(_QUERIES)}")
        self._page_size = page_size
        self._queries_per_day = queries_per_day

    def fetch_page(
        self, dataset: Dataset, target: SyncTarget, window: DateRange, cursor: int
    ) -> Page:
        rows = self._rows(dataset, target, window)
        chunk = rows[cursor : cursor + self._page_size]
        end = cursor + len(chunk)
        return Page(rows=chunk, next_cursor=end if end < len(rows) else None)

    def _rows(self, dataset: Dataset, target: SyncTarget, window: DateRange) -> Sequence[Row]:
        if dataset is Dataset.GSC_DAILY:
            return self._gsc(target, window)
        pages = self._ga4_pages(target, window)
        if dataset is Dataset.GA4_PAGE_DAILY:
            return pages
        # Totals are the sum of the page rows, so the two datasets always agree
        sessions = sum(p.sessions for p in pages)
        views = sum(p.screen_page_views for p in pages)
        return [
            Ga4TotalsRow(
                window.start, window.end, int(sessions * _USERS_PER_SESSION), sessions, views
            )
        ]

    def _gsc(self, target: SyncTarget, window: DateRange) -> list[GscRow]:
        base = _base_url(target.gsc_site_url)
        rows: list[GscRow] = []
        for offset in range(window.days):
            day = window.start + timedelta(days=offset)
            # Seeded per day, so any window sees the same numbers for the same day
            rng = random.Random(f"{target.client_id}:{Dataset.GSC_DAILY.value}:{day}")
            for rank in sorted(rng.sample(range(len(_QUERIES)), self._queries_per_day)):
                impressions = int(rng.uniform(0.6, 1.4) * 4000 / (1 + rank)) + 5
                position = min(40.0, max(1.0, 1 + rank * 0.7 + rng.uniform(-0.5, 0.5)))
                # Click-through rate falls as position gets worse
                clicks = min(
                    impressions, int(impressions * 0.3 / position**1.1 * rng.uniform(0.7, 1.3))
                )
                rows.append(
                    GscRow(
                        metric_date=day,
                        query=_QUERIES[rank],
                        page=base + _PATHS[rank % len(_PATHS)],
                        clicks=clicks,
                        impressions=impressions,
                        ctr=clicks / impressions,
                        position=round(position, 2),
                    )
                )
        return rows

    def _ga4_pages(self, target: SyncTarget, window: DateRange) -> list[Ga4PageRow]:
        rows: list[Ga4PageRow] = []
        for offset in range(window.days):
            day = window.start + timedelta(days=offset)
            rng = random.Random(f"{target.client_id}:{Dataset.GA4_PAGE_DAILY.value}:{day}")
            for rank, path in enumerate(_PATHS):
                sessions = int(rng.uniform(0.7, 1.3) * 200 / (1 + rank)) + 3
                views = int(sessions * rng.uniform(1.1, 2.2))
                rows.append(Ga4PageRow(day, path, sessions, views))
        return rows
