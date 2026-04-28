"""Measure the three performance claims of ReportPilot and write docs/benchmark.md.

Run: uv run python scripts/benchmark.py
Numbers depend on the machine. Run it on your own computer before quoting any of them.
"""

import platform
import random
import sqlite3
import statistics
import sys
import tempfile
import time
from collections.abc import Callable
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from seed_synthetic import seed
from sqlalchemy import Engine, event, text

from reportpilot import registry  # noqa: F401
from reportpilot.core.database import Base, make_engine, make_session_factory, session_scope
from reportpilot.features.clients import ClientCreate, ClientService
from reportpilot.features.metrics import MetricsRepository
from reportpilot.features.reports.models import Report, ReportSection
from reportpilot.features.reports.repository import ReportRepository

OUT = Path(__file__).resolve().parent.parent / "docs" / "benchmark.md"
START = date(2026, 11, 1)
RUNS = 7


def median_ms(fn: Callable[[], Any], runs: int = RUNS) -> float:
    # The median of several runs is steadier than a single timing
    samples = []
    for _ in range(runs):
        began = time.perf_counter()
        fn()
        samples.append((time.perf_counter() - began) * 1000)
    return statistics.median(samples)


def count_queries(engine: Engine, fn: Callable[[], Any]) -> int:
    counter = {"n": 0}

    def on_execute(*_args: Any) -> None:
        counter["n"] += 1

    event.listen(engine, "before_cursor_execute", on_execute)
    try:
        fn()
    finally:
        event.remove(engine, "before_cursor_execute", on_execute)
    return counter["n"]


def bench_upsert(workdir: Path) -> list[str]:
    clients, days, per_day = 3, 30, 1000
    db = workdir / "upsert.db"
    began = time.perf_counter()
    first = seed(db, clients, START, days, per_day, 42)
    first_s = time.perf_counter() - began
    # Same seed again: every row already exists, so every row takes the UPDATE branch
    began = time.perf_counter()
    again = seed(db, clients, START, days, per_day, 42)
    again_s = time.perf_counter() - began
    return [
        "| Run | Rows | Seconds | Rows per second |",
        "|---|---|---|---|",
        f"| First load (all inserts) | {first:,} | {first_s:.2f} | {first / first_s:,.0f} |",
        f"| Same data again (all updates) | {again:,} | {again_s:.2f} | {again / again_s:,.0f} |",
    ]


def bench_index(workdir: Path) -> list[str]:
    db = workdir / "upsert.db"
    engine = make_engine(f"sqlite:///{db}")
    narrow = (START.isoformat(), (START + timedelta(days=6)).isoformat())
    agg = (
        "SELECT query, SUM(clicks) AS c FROM {t} "
        "WHERE client_id = 1 AND metric_date BETWEEN :a AND :b "
        "GROUP BY query ORDER BY c DESC, query LIMIT 10"
    )
    lines: list[str] = []
    with engine.begin() as conn:
        conn.execute(text("DROP TABLE IF EXISTS gsc_flat"))
        # Same rows, but no unique constraint and so no index
        conn.execute(
            text(
                "CREATE TABLE gsc_flat AS SELECT client_id, metric_date, query, page, clicks, "
                "impressions, ctr, position FROM gsc_daily_metrics"
            )
        )
        total = conn.execute(text("SELECT COUNT(*) FROM gsc_daily_metrics")).scalar()
        week = conn.execute(
            text(
                "SELECT COUNT(*) FROM gsc_daily_metrics WHERE client_id = 1 AND metric_date BETWEEN :a AND :b"
            ),
            {"a": narrow[0], "b": narrow[1]},
        ).scalar()
        plans = {}
        for label, table in (("with index", "gsc_daily_metrics"), ("without index", "gsc_flat")):
            plan = conn.execute(
                text("EXPLAIN QUERY PLAN " + agg.format(t=table)), {"a": narrow[0], "b": narrow[1]}
            ).fetchall()
            plans[label] = " / ".join(str(r[3]) for r in plan)

    def run(table: str) -> Callable[[], Any]:
        def go() -> Any:
            with engine.connect() as conn:
                return conn.execute(
                    text(agg.format(t=table)), {"a": narrow[0], "b": narrow[1]}
                ).fetchall()

        return go

    indexed = median_ms(run("gsc_daily_metrics"))
    flat = median_ms(run("gsc_flat"))
    same = run("gsc_daily_metrics")() == run("gsc_flat")()
    lines += [
        f"Table size: {total:,} rows. The query reads one client and 7 days, which is {week:,} rows.",
        "",
        "| Table | Median time | Query plan |",
        "|---|---|---|",
        f"| With the natural key index | {indexed:.2f} ms | `{plans['with index']}` |",
        f"| Without any index | {flat:.2f} ms | `{plans['without index']}` |",
        "",
        f"Speedup: **{flat / indexed:.1f}x**. Both tables returned identical results: {same}.",
    ]
    # Application level numbers through the real repository
    factory = make_session_factory(engine)
    end = START + timedelta(days=29)

    def top() -> Any:
        with session_scope(factory) as s:
            return MetricsRepository(s).top_queries(1, START, end)

    def totals() -> Any:
        with session_scope(factory) as s:
            return MetricsRepository(s).search_totals(1, START, end)

    lines += [
        "",
        "Through the repository, one client and the whole month "
        f"({30 * 1000:,} rows): `top_queries` {median_ms(top):.1f} ms, "
        f"`search_totals` {median_ms(totals):.1f} ms.",
    ]
    engine.dispose()
    return lines


def bench_n_plus_one(workdir: Path) -> list[str]:
    rows = [
        "| Reports (N) | Naive queries | Fixed queries | Naive time | Fixed time | Speedup |",
        "|---|---|---|---|---|---|",
    ]
    sections = 5
    for n in (10, 100, 500):
        engine = make_engine(f"sqlite:///{workdir / f'n1_{n}.db'}")
        Base.metadata.create_all(engine)
        factory = make_session_factory(engine)
        client = ClientService(factory).create(ClientCreate(name="N Plus One"))
        with session_scope(factory) as s:
            for i in range(n):
                month = f"{2000 + i // 12}-{i % 12 + 1:02d}"
                report = Report(client_id=client.id, month=month, status="complete", summary={})
                report.sections = [
                    ReportSection(kind=f"k{j}", position=j, payload={"i": i})
                    for j in range(sections)
                ]
                s.add(report)

        def naive(factory: Any = factory, cid: int = client.id) -> int:
            with session_scope(factory) as s:
                return sum(len(r.sections) for r in ReportRepository(s).list_for_client_naive(cid))

        def fixed(factory: Any = factory, cid: int = client.id) -> int:
            with session_scope(factory) as s:
                return sum(len(r.sections) for r in ReportRepository(s).list_for_client(cid))

        assert naive() == fixed() == n * sections
        q_naive, q_fixed = count_queries(engine, naive), count_queries(engine, fixed)
        t_naive, t_fixed = median_ms(naive), median_ms(fixed)
        rows.append(
            f"| {n} | {q_naive} | {q_fixed} | {t_naive:.1f} ms | {t_fixed:.1f} ms | {t_naive / t_fixed:.1f}x |"
        )
        engine.dispose()
    return rows


def main() -> None:
    random.seed(0)
    with tempfile.TemporaryDirectory() as tmp:
        workdir = Path(tmp)
        print("benchmarking upsert...", file=sys.stderr)
        upsert = bench_upsert(workdir)
        print("benchmarking index...", file=sys.stderr)
        index = bench_index(workdir)
        print("benchmarking N+1...", file=sys.stderr)
        n1 = bench_n_plus_one(workdir)

    with closing(sqlite3.connect(":memory:")) as conn:
        sqlite_version = conn.execute("select sqlite_version()").fetchone()[0]
    env = (
        f"Python {platform.python_version()}, SQLite {sqlite_version}, "
        f"{platform.system()} {platform.machine()}, {platform.processor() or 'unknown cpu'}"
    )
    document = "\n".join(
        [
            "# Benchmark results",
            "",
            "Generated by `scripts/benchmark.py`. These numbers were measured on the machine below.",
            "**Run the script on your own computer before quoting any number in a resume or interview**,",
            "because timings change with the hardware. Query counts do not, they are structural.",
            "",
            f"Environment: {env}",
            f"Timings are the median of {RUNS} runs. Data is synthetic and deterministic (seed 42).",
            "",
            "## 1. Upsert throughput",
            "",
            *upsert,
            "",
            "Each day is one transaction of 1,000 rows, like one page per transaction in the real sync.",
            "",
            "## 2. Index effect on range aggregates",
            "",
            *index,
            "",
            "## 3. N+1 query fix",
            "",
            "Each report has 5 sections. The naive listing lazy loads sections one report at a time.",
            "The fixed listing uses `selectinload`.",
            "",
            *n1,
            "",
            "Query counts are exact: the naive listing needs `1 + N` queries, the fixed one always needs 2.",
            "",
        ]
    )
    OUT.write_text(document, encoding="utf-8")
    print(document)


if __name__ == "__main__":
    main()
