"""Fill a database with synthetic Search Console rows, for benchmarking and demos.

Run: uv run python scripts/seed_synthetic.py --db ./bench.db --clients 3 --days 30
The data is deterministic for a given --seed, and re-running it is safe because it uses
the same idempotent upsert as the real sync.
"""

import argparse
import random
import time
from datetime import date, timedelta
from pathlib import Path

from reportpilot import registry  # noqa: F401  (registers every table on Base.metadata)
from reportpilot.core.database import Base, make_engine, make_session_factory, session_scope
from reportpilot.features.clients import ClientCreate, ClientService
from reportpilot.features.metrics import GscRow, MetricsRepository


def generate_gsc_rows(day: date, rows_per_day: int, rng: random.Random) -> list[GscRow]:
    # Distinct query ids per day keep the natural key (date, query, page) unique
    pool = rows_per_day * 2
    rows: list[GscRow] = []
    for q in rng.sample(range(pool), rows_per_day):
        impressions = rng.randint(5, 5000)
        clicks = rng.randint(0, max(1, impressions // 10))
        rows.append(
            GscRow(
                metric_date=day,
                query=f"synthetic query {q}",
                page=f"https://example.com/p/{q % 400}",
                clicks=clicks,
                impressions=impressions,
                ctr=clicks / impressions,
                position=round(rng.uniform(1.0, 40.0), 2),
            )
        )
    return rows


def seed(
    db_path: Path, clients: int, start: date, days: int, rows_per_day: int, seed_value: int
) -> int:
    engine = make_engine(f"sqlite:///{db_path}")
    Base.metadata.create_all(engine)
    factory = make_session_factory(engine)
    service = ClientService(factory)
    total = 0
    try:
        for c in range(clients):
            name = f"Bench Client {c + 1}"
            try:
                client = service.resolve(f"bench-client-{c + 1}")
            except Exception:  # noqa: BLE001  (a missing client means we create it)
                client = service.create(ClientCreate(name=name))
            # One rng per client, so every client gets different but repeatable numbers
            rng = random.Random(f"{seed_value}:{client.id}")
            for offset in range(days):
                rows = generate_gsc_rows(start + timedelta(days=offset), rows_per_day, rng)
                # One transaction per day, like one page per transaction in the real sync
                with session_scope(factory) as s:
                    total += MetricsRepository(s).upsert_gsc(client.id, rows)
    finally:
        engine.dispose()
    return total


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=Path("bench.db"))
    parser.add_argument("--clients", type=int, default=3)
    parser.add_argument("--start", type=date.fromisoformat, default=date(2026, 11, 1))
    parser.add_argument("--days", type=int, default=30)
    parser.add_argument("--rows-per-day", type=int, default=1000)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    began = time.perf_counter()
    total = seed(args.db, args.clients, args.start, args.days, args.rows_per_day, args.seed)
    elapsed = time.perf_counter() - began
    print(
        f"upserted {total:,} rows into {args.db} in {elapsed:.2f}s ({total / elapsed:,.0f} rows/s)"
    )


if __name__ == "__main__":
    main()
