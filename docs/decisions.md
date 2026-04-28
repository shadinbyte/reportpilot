# Design decisions

Each entry says what was decided, why, and what it costs. Entries 1 to 4 come from the original
design, the rest were made or confirmed while building.

## 1. Feature-based layout, not layer-based
Changing one feature touches one folder. The cost is some repeated structure per feature.

## 2. No cross-feature `relationship()`
Features know each other only by `client_id: int`. This keeps coupling low and features easy to
split out. The cost is that joins across features are written by hand where needed.

## 3. SQLite
Zero setup, so a reviewer can run the project with one command. Limitation: a single writer, so
heavy concurrent load needs PostgreSQL. The repository layer is separate, but the upsert currently
uses the SQLite dialect, so a move to PostgreSQL is a small change, not a free one. This is on the
roadmap, it is not a claim.

## 4. `pipeline` is its own feature
Orchestration stays out of business logic. `pipeline` is the only feature allowed to call the others.

## 5. GA4 users live in `ga4_period_totals`
`totalUsers` is not additive: summing it over days or pages counts one person many times. The
report asks GA4 for the whole period without dimensions and stores that. Consequence: users can
only be shown for a period that was synced as exactly that period.

## 6. Audit tables have no foreign keys
`sync_runs` and `deliveries` keep a plain `client_id` and a logical `(client_id, month)` key, so
history survives a deleted client and `delivery` never imports `reports`.

## 7. Python 3.14, with 3.15 as informational
Python 3.14 has been out for over a year with eight patch releases, so it is the safe choice.
CI runs 3.15 with `continue-on-error`. `requires-python` is `>=3.14`. The source uses 3.14 only syntax
(`except A, B:` without parentheses in `gsc.py`), so it does not run on 3.12 or 3.13 as it is. On
3.12 only that file failed to compile.

## 8. APScheduler stays on 3.x
Version 4 is still an alpha series on PyPI (checked 2026-12-08), so it is pinned `<4`. The
scheduler is only the self-host option. GitHub Actions cron is the primary one.

## 9. `httpx2` as a dev dependency
Starlette 1.x prefers `httpx2` for `TestClient` and warns when only `httpx` is installed. It is a
test-only dependency.

## 10. The monthly workflow keeps its database as an artifact
The Actions cache is evicted after a week without use, and this job runs once a month, so a cache
would silently lose the database. Artifacts live 90 days. The next run downloads the last one.

## 11. The mock source seeds per day, not per window
A given day returns the same numbers in a 7-day window and in a full-month window, like a real
API. Seeding per window would make a re-sync change days that were already stored.

## 12. The previous month comes from earlier runs
A first report has `n/a` in the comparison column, because last month was never synced. Run the
previous month first, or accept `n/a`. Automatic backfill is a possible improvement, it would
double the API calls on the first run.

## 13. Token bucket capacity is never below one token
A limit of 30 requests per minute is 0.5 per second. With capacity 0.5 the bucket could never hold
the one token `acquire()` asks for, so it would sleep forever. Found during review of the design,
fixed. `acquire()` also refuses requests larger than the capacity, and a test covers that guard.
The capacity rule in `build_gsc_limiter` itself has no test in the lean suite.

## 14. Dataclasses on the hot path, Pydantic at the boundaries
Metric rows are frozen dataclasses with slots. Pydantic is used for input validation and HTTP
schemas, where validation is the point.

## 15. The logger resolves `stderr` at call time
Binding the stream when logging is configured broke any code that later replaced `sys.stderr`.
Logs go to stderr so stdout stays free for command output.

## 16. A fixed list of tests, checked against the docs
The suite is the 16 tests in the LLD table, one per invariant. An earlier round of AI assisted test
writing produced many overlapping files, which cost time and hid the real failures. `CLAUDE.md` now
says a test is never replaced to make a failure go away, and `make docs` fails when the table, the
counts or a documented path drift from the code. The cost is that a new test needs a docs edit too.
