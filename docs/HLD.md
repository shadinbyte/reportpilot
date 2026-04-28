# High Level Design

This document describes what ReportPilot is, how it is structured, and why. It matches the
implementation in this repository. For module level contracts see [LLD.md](LLD.md), for the
reasoning behind individual choices see [decisions.md](decisions.md).

## 1. Purpose and scope

SEO agencies owe retainer clients a monthly report. ReportPilot automates it: it pulls Google
Search Console and GA4 data, stores it, builds a month over month report, renders it, and
delivers it.

| Item | Value |
|---|---|
| Type | Portfolio project, built around an agency monthly reporting workflow |
| Users | An agency analyst running a CLI, a CI job, or a small internal HTTP API |
| Deployment | Single process, SQLite file, no external services except Google and SMTP |
| In scope | Sync, storage, report build and render, file and email delivery, scheduling |
| Out of scope | A web UI, authentication on the API, multi tenant hosting, PDF output, charts |

## 2. Requirements

### Functional

| ID | Requirement | Where it lives |
|---|---|---|
| FR-1 | Manage clients (name, GSC property, GA4 property, report email) | `clients` |
| FR-2 | Sync Search Console daily rows per query and page | `sync`, `metrics` |
| FR-3 | Sync GA4 page rows per day and whole period totals | `sync`, `metrics` |
| FR-4 | Store data idempotently, so re-syncing never duplicates | `metrics` |
| FR-5 | Build a monthly report with a previous month comparison | `reports` |
| FR-6 | Render the report as Markdown and HTML | `reports` |
| FR-7 | Deliver to a folder and, when configured, by email | `delivery` |
| FR-8 | Run everything with one command, or through an HTTP API | `pipeline`, `cli`, `main` |
| FR-9 | Run on a monthly schedule | GitHub Actions cron, `pipeline.scheduler` |
| FR-10 | Keep an audit trail of syncs and deliveries | `sync_runs`, `deliveries` |

### Non functional

| Quality | How it is met |
|---|---|
| Correctness | Impression weighted position, CTR from sums, GA4 users stored per period, `None` instead of fake zeros |
| Reliability | Retry with backoff, rate limiting, per dataset isolation, one transaction per page |
| Testability | Ports and adapters, a deterministic mock source, injectable clock and sleep |
| Security | Read only scopes, secrets never logged, escaped output, path traversal checks |
| Maintainability | Feature folders, strict typing, an architecture contract checked in CI |
| Portability | Zero setup: Python, `uv`, SQLite |

## 3. Architecture

### Style

A feature based modular monolith. Each feature owns its models, repository and service. Where a
feature needs something external it defines a port (a `Protocol`) and an adapter implements it.

```text
              cli.py, main.py            entry points (Typer, FastAPI)
                    |
              bootstrap.py               composition root
                    |
               pipeline                  the only orchestrator
                    |
   clients   sync   reports   delivery   independent features
                    |
                 metrics                 rows, upserts, SQL aggregates
                    |
                  core                   settings, errors, database, logging, retry
```

### Rules

1. Imports point downward only. `core` knows nothing about features.
2. The four middle features never import each other.
3. A feature is imported by others only through its `__init__.py`.
4. Only `bootstrap.py` imports concrete adapters.
5. There is no ORM `relationship()` across features, features share only `client_id: int`.

Rules 1 and 2 are checked by `import-linter` in CI.

### Ports and adapters

| Port (owner) | Adapters |
|---|---|
| `MetricsSource` (`sync`) | `GscSource`, `Ga4Source`, `MockSource` |
| `DeliveryChannel` (`delivery`) | `FileChannel`, `EmailChannel` |

Because the service depends on the port, the whole pipeline runs in tests with no network.

## 4. Technology stack

Exact versions are pinned in `uv.lock`, and `pyproject.toml` holds the minimums. Only the lines
that shape the code are named here.

| Area | Choice |
|---|---|
| Language | Python 3.14 |
| API | FastAPI, Starlette 1.x, uvicorn |
| CLI | Typer |
| ORM and migrations | SQLAlchemy 2.1, Alembic |
| Validation and settings | Pydantic 2, pydantic-settings |
| Google | google-api-python-client, google-analytics-data, google-auth |
| Resilience | tenacity |
| Reports | Jinja2, Markdown |
| Logging | structlog |
| Scheduling (optional) | APScheduler 3.x (`<4`, version 4 is alpha only) |
| Quality | Ruff, mypy, import-linter, pytest, pytest-cov, httpx2 |
| Packaging | uv |

## 5. Data model

Eight tables. Natural keys carry the idempotency guarantee.

| Table | Natural key | Notes |
|---|---|---|
| `clients` | `name`, `slug` both unique | Slug is the safe form used in file paths |
| `gsc_daily_metrics` | `(client_id, metric_date, query, page)` | Search Console rows |
| `ga4_daily_metrics` | `(client_id, metric_date, page_path)` | Sessions and pageviews |
| `ga4_period_totals` | `(client_id, period_start, period_end)` | Users, sessions, pageviews for the whole period |
| `reports` | `(client_id, month)` | One report per client and month |
| `report_sections` | ordered by `position` | JSON payload per section |
| `sync_runs` | none | Audit log, no foreign key on purpose |
| `deliveries` | none | Audit log, no foreign key on purpose |

Metric tables and reports cascade on client delete. Audit tables keep history. Column level
detail is in [LLD.md](LLD.md#3-database-schema).

GA4 users live in their own table because `totalUsers` is not additive: adding it across days or
pages counts the same person many times.

## 6. Key flows

### Running the pipeline

```text
run(client, month)
  1. resolve the client by id or slug
  2. parse the month, reject future months, cap the period at today if still in progress
  3. sync every dataset that has an identifier and a source
  4. if every applicable dataset failed, stop: no report is better than a misleading one
  5. build the report from the stored data and replace any earlier report for that month
  6. render Markdown and HTML
  7. deliver through every channel, each isolated from the others
  8. return a summary with an exit code: 0 ok, 10 partial, 20 failed
```

### Syncing one dataset

```text
mark any stale "running" run as abandoned, then start a new run
loop with cursor = 0
    wait for a rate limit token
    fetch one page, retrying transient errors with backoff
    upsert the page in its own transaction
    cursor = next cursor, or stop
finish the run as success, or failed with the error text
```

A transient error is retried, a permanent one is not. Anything that is not a source error
(a configuration or programming bug) is not hidden: it propagates.

## 7. Reliability

| Failure | Behavior |
|---|---|
| 429, 5xx, timeout, connection error | Retry with exponential backoff and jitter, honour `Retry-After`, then fail that dataset |
| 400, 401, 403 (not quota), 404 | Fail that dataset at once, no retry |
| One dataset fails | The other datasets still sync, the report is `partial` and names what is missing |
| Failure on page N | Pages before N are kept, the next run completes the rest |
| One delivery channel fails | The other channels still run, the run exits with code 10 |
| Process dies mid run | The `running` row is marked `abandoned` by the next run |

The full table with status codes is in [LLD.md](LLD.md#4-error-handling).

## 8. Security and privacy

- Google access is read only, and each client gets only the scope it needs.
- The SMTP password is a `SecretStr`. Log keys containing `password`, `secret`, `token`,
  `authorization` or `credential` are masked.
- Error messages carry the exception type for SMTP and never the credential file content.
- Search queries and client names are escaped before Markdown or HTML output.
- File delivery validates the slug and month by pattern and checks the resolved path, including
  symlinks.
- The HTTP API has no authentication. It is meant for a trusted network or local use. Run responses
  leave out server file paths.

## 9. Performance and scalability

Measured results are in [performance.md](performance.md). In short: about 80,000 rows per second
for upserts, report listing needs 2 queries however many reports exist, and aggregates run in SQL.

The first limit reached is SQLite's single writer, not the code. The repository boundary and the
Alembic setup keep a move to PostgreSQL small, but the upsert statement is SQLite specific today.

## 10. Deployment and operations

| Mode | How |
|---|---|
| Local | `uv sync`, `alembic upgrade head`, `reportpilot run ...` |
| CI | `ci.yml`: lint, strict types, architecture contract, tests, on Python 3.14 (3.15 informational) |
| Scheduled | `monthly-report.yml`: cron on day 2 at 06:00 UTC, restores the newest database artifact, imports clients from a secret, runs `run-all`, uploads reports and the database |
| Self host | `reportpilot schedule` runs the same job in process with APScheduler |

The monthly workflow keeps the database as an artifact with 90 day retention, because the Actions
cache is evicted after a short time without use and this job runs once a month.

## 11. Risks and limitations

| Risk | Impact | Status |
|---|---|---|
| Live Google and SMTP never exercised | Adapter bugs could surface on first real use | Open: run one real sync before relying on it |
| GitHub workflows never executed | A wrong secret or permission could fail the first scheduled run | Open: `actionlint` clean, steps simulated locally |
| Search Console hides anonymized queries | Totals lower than the web interface | Accepted, documented |
| First report has no previous month | Comparison column shows `n/a` | Accepted, run the earlier month first |
| SQLite single writer | Limits concurrent load | Accepted, PostgreSQL is on the roadmap |
| Concurrent runs for one client | A run can be mislabelled abandoned | Accepted for a single operator tool |
| Python 3.15 untested locally, Python 3.12 not supported | Source uses 3.14 only syntax (`except A, B:` in `gsc.py`) | 3.15 runs informationally in CI |

## 12. Roadmap

1. PDF output and charts.
2. PostgreSQL support.
3. Automatic backfill of the previous month on the first run.
4. A Dockerfile.

## 13. How the facts in this document were checked

| Fact | Check |
|---|---|
| Dependency versions | Pinned in `uv.lock`, resolved on 2026-12-14 and exercised by the test suite |
| APScheduler 4 is alpha | PyPI release list, only `4.0.0a*` versions exist |
| `httpx2` for `TestClient` | Starlette and FastAPI testing documentation, and the installed packages |
| Python 3.14 support dates | The Python developer guide status table and PEP 790 |
| GitHub Action versions | `actions/checkout` latest release through the GitHub API, the others by listing tags with `git ls-remote` |
| Behavior of the main invariants | The 16 tests listed in [LLD.md](LLD.md#7-test-strategy) |
| Docs match the code | `make docs` (`scripts/check_docs.py`) in CI |
