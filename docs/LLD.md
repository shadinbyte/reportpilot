# Low Level Design

Module contracts, database schema, error handling, configuration and test strategy. It describes
the code in `src/reportpilot`, and it does not copy the code, read the source for that. For the
big picture see [HLD.md](HLD.md).

## 1. Conventions

| Topic | Rule |
|---|---|
| Layout | `src/reportpilot/{core,features/<name>}`, tests mirror the source layout |
| Layers | `core` < `metrics` < `clients, sync, reports, delivery` < `pipeline` < `bootstrap` < `cli, main` |
| Feature files | `models.py` (ORM), `schemas.py`, `repository.py`, `service.py`, `ports.py` where needed, `__init__.py` is the public API |
| Transactions | A service owns the transaction through `session_scope`. A repository never commits, it only flushes |
| Types | `mypy --strict` on `src`, `tests` and `scripts`. Hot path rows are frozen dataclasses with slots, Pydantic is used at the boundaries |
| Time | Timestamps are naive UTC through `utcnow()`. `DateRange` is inclusive |
| Errors | Expected failures derive from `ReportPilotError`. Anything else is a bug and is not swallowed |
| Style | Ruff, line length 100. A short plain comment sits above each step |

## 2. Modules

### 2.1 `core`

| File | Contract |
|---|---|
| `config.py` | `Settings` (pydantic-settings), prefix `REPORTPILOT_`, `.env` supported, `get_settings()` is cached. `populate_by_name` is on so the Google alias field also accepts its field name |
| `errors.py` | `ReportPilotError` with `ConfigError`, `InvalidInputError`, `NotFoundError`, `SourceError` (`TransientSourceError` carries `retry_after`, `PermanentSourceError`), `DeliveryError` |
| `timeutil.py` | `DateRange(start, end)` rejects reversed ranges. `parse_month("2026-11")` gives the first and last day. `previous_month`, `month_label`, `utcnow` |
| `database.py` | `Base` with a naming convention for constraints. `make_engine` sets `journal_mode=WAL`, `foreign_keys=ON`, `busy_timeout=5000` on every connection, and uses `StaticPool` for in memory URLs. `session_scope` commits, or rolls back and re-raises |
| `logging.py` | structlog to stderr, resolved at call time. Keys containing `password`, `secret`, `token`, `authorization` or `credential` are masked. Colors only on a terminal, JSON optional |

### 2.2 `core.resilience`

**`call_with_retry(fn, policy, sleep=, on_retry=)`**

- Retries only `TransientSourceError`. `reraise=True`, so callers see the real error.
- Wait is exponential with jitter (about 1, 2, 4, 8 seconds plus up to 1), takes the larger of that
  and `retry_after`, and never exceeds `max_delay_s`.
- `RetryPolicy` defaults: 5 attempts counting the first, base 1 s, cap 60 s.

**`TokenBucket(rate_per_s, capacity, clock=, sleep=)`**

- Thread safe, blocking. Refills by elapsed time up to capacity. Sleeps outside the lock.
- `acquire(n)` with `n` above the capacity raises `ValueError` instead of sleeping forever.
- `bootstrap.build_gsc_limiter` keeps capacity at one token or more, so a limit under 60 per minute
  still works.

### 2.3 `clients`

- `Client` model, `ClientCreate` and `ClientOut` schemas, `ClientRepository`, `ClientService`.
- `ClientCreate`: name 1 to 200 characters, GA4 property id digits only, email shape checked, blank
  strings become `None`.
- `slugify` turns anything outside `[a-z0-9]` into a dash and rejects names with no letters or
  digits. Two names with the same slug clash.
- `ClientService.create` maps a database uniqueness error to `InvalidInputError`. `resolve(ref)`
  treats an all digit reference as an id and anything else as a slug, and raises `NotFoundError`.

### 2.4 `metrics`

- Three models, each with a unique constraint on its natural key, which doubles as the range index.
- `MetricsRepository` writes with `INSERT ... ON CONFLICT DO UPDATE` through `executemany`. An empty
  input writes nothing.
- Reads aggregate in SQL:
  - `search_totals`: sums, CTR as `sum(clicks) / sum(impressions)`, position as
    `sum(position * impressions) / sum(impressions)`. No rows gives `None`.
  - `top_queries`, `top_search_pages`, `top_traffic_pages`: grouped, ordered by clicks (or
    pageviews) descending and then by key, so ties are deterministic.
  - `site_totals`: exact `(start, end)` match only, because users cannot be added across ranges.

### 2.5 `sync`

**Port.** `MetricsSource` has `datasets: frozenset[Dataset]` and
`fetch_page(dataset, target, window, cursor) -> Page(rows, next_cursor)`. `Dataset` is
`gsc_daily`, `ga4_page_daily`, `ga4_period_totals`.

**`SyncService.sync(target, window, datasets)`**

1. For each dataset, skip it when no source serves it, or the client lacks the identifier
   (`gsc_site_url` for GSC, `ga4_property_id` for GA4). A skip is not an error.
2. In one transaction, mark stale `running` rows abandoned and insert a new `running` row.
3. Loop: take a rate limit token (GSC only), fetch with retry, upsert the page in its own
   transaction, follow `next_cursor`.
4. On `SourceError` mark the run `failed` with the message and return a `failed` result. On success
   mark it `success`. Other exceptions propagate and leave the row `running`.

**Adapters**

| Adapter | Details |
|---|---|
| `GscSource` | Search Analytics query with dimensions `date, query, page`, `startRow` paging, `rowLimit` 1 to 25,000, `dataState=final`. A full page means maybe more. 429 and 5xx are transient, and so is a 403 whose reason is `rateLimitExceeded`, `userRateLimitExceeded` or `quotaExceeded`. Other 4xx are permanent |
| `Ga4Source` | `run_report` with `offset` paging, `limit` 1 to 250,000. Page rows use dimensions `date, pagePath`. Totals use no dimension. Stops on an empty page even if `row_count` says more. Codes 429 and 5xx are transient |
| `MockSource` | Per day seeding from `client:dataset:day`, so any window returns the same numbers for the same day. 30 query pool, 6 paths, 12 queries per day by default. Totals equal the sum of page rows, users are 0.72 of sessions |
| `auth.load_credentials(path, scopes)` | Service account file, read only scopes `webmasters.readonly` and `analytics.readonly`. Messages never include file content |

### 2.6 `reports`

- **`build_report(request, current, previous)`** is a pure function. It returns a draft with five
  sections in a fixed order: `overview`, `comparison`, `top_queries`, `top_search_pages`,
  `top_traffic_pages`.
- Change rules: any missing side gives `None`, a previous value of zero gives no percent, nothing is
  ever replaced by 0.
- Status is `partial` when a dataset is unavailable or the month is in progress, otherwise
  `complete`. Warnings say which.
- **Renderer.** Jinja2 with `StrictUndefined`, then Markdown with the tables extension. Every value
  derived from outside goes through the `cell` filter (HTML escape, Markdown syntax escaped, `|` escaped, newlines removed).
  The comparison table shows CTR as a percentage, and labels a position change `(improved)` or
  `(declined)` because a smaller position is better.
- **`ReportRepository.replace`** keeps one report per `(client, month)` and replaces its sections.
  `get` and `list_for_client` use `selectinload`. `list_for_client_naive` stays lazy on purpose as
  the benchmark baseline and must not be used by application code.
- **`ReportService.generate`** reads both periods, builds and stores the draft in one transaction.
  The top lists have 10 items.

### 2.7 `delivery`

| Channel | Contract |
|---|---|
| `FileChannel(output_dir)` | Slug must match `^[a-z0-9][a-z0-9-]*$` and month `^\d{4}-\d{2}$`. The resolved folder must stay inside the root, which also stops symlinks. Writes `<slug>/<month>.md` and `.html`, overwriting. Filesystem errors become `DeliveryError` |
| `EmailChannel(...)` | No recipient gives `skipped` without connecting. Otherwise STARTTLS, login only when credentials exist, plain text part plus HTML alternative. `SMTPException`, `OSError` and `ValueError` (a header with a line break) become `DeliveryError` that carries only the exception type |

`DeliveryService.deliver` runs every channel, turns a `DeliveryError` into a `failed` result so the
next channel still runs, and writes one `deliveries` row per result, including skips.

### 2.8 `pipeline`

`PipelineService.run(client_ref, month)` follows the flow in HLD section 6 and never raises a
`ReportPilotError`, it returns a `RunSummary`:

| Field | Meaning |
|---|---|
| `sync` | Per dataset results, `None` if the run stopped earlier |
| `report_id` | Set once a report exists |
| `deliveries` | One result per channel |
| `warnings`, `error` | Human readable reasons |
| `exit_code` | No report gives `20`. A failed dataset or delivery gives `10`. Otherwise `0` |

A month that is still running is capped at today and adds the warning `month is still in progress`.
That alone does not lower the exit code.

`run_isolated(client_ref, month)` calls `run` and turns any other exception into a failed `RunSummary`
(exit code `20`, the cause is logged). `run-all` and the scheduler use it, so one client's bug never
stops the others. A single `run` still lets a bug propagate.

`scheduler.py` has `previous_month_label`, `run_all_for_previous_month` (one exit code per client)
and `start_blocking_scheduler` (APScheduler cron, day 2, 06:00 UTC).

### 2.9 `bootstrap` and `registry`

- `build_container(settings, sources=, channels=, create_tables=)` wires everything and returns a
  `Container`. Tests inject sources and channels. `create_tables` is for tests and demos, real
  databases use Alembic.
- Google imports are lazy, so mock mode works with the Google libraries unused. Each Google client
  is built with only its own scope, and the HTTP timeout is set on the `httplib2` object.
- Email delivery is added only when both `smtp_host` and `smtp_from` are set.
- `registry.py` imports every model so `Base.metadata` is complete. Only Alembic, tests and
  `bootstrap` import it.

### 2.10 `cli`

Typer app. A command that needs a container builds one from the environment unless the test passes
one through `ctx.obj`. A `ReportPilotError` while building (for example a missing key) prints
`error: ...` and exits `20`. A container the CLI built is disposed when the command ends.

| Command | Exit codes |
|---|---|
| `run` | The pipeline exit code |
| `run-all` | The worst code of all clients, `0` when there are none. A crash in one client counts as `20` and does not stop the others |
| `sync` | `0`, `10` if a dataset failed, `20` if all failed or the client is unknown |
| `client add`, `client import` | `2` on invalid input, duplicates in `add` also `2`. `import` checks every entry and slug before writing, then skips existing clients |
| `client list`, `schedule` | `0` |

### 2.11 `main` (HTTP API)

`create_app(container)` and `create_default_app()` for uvicorn `--factory`. Handlers are synchronous
and one session is opened per request where a session is needed.

| Route | Result |
|---|---|
| `GET /health` | `{"status": "ok"}` after a real `SELECT 1`, `500` if the database is down |
| `GET /clients` | List of `ClientOut` |
| `GET /clients/{id}/reports` | Reports with sections, `404` for an unknown client |
| `GET /reports/{id}` | One report, `404` if missing |
| `GET /reports/{id}/render` | `{markdown, html}`, `404` if missing |
| `POST /runs` | `200` with a `RunOut`, `400` when no report was produced, `422` for an empty field |

`RunOut` carries dataset and delivery statuses and warnings. It leaves out file paths.

## 3. Database schema

Managed by Alembic (`migrations/`, batch mode, `compare_type` on). A test applies the migration and
fails if a model drifts from it.

| Table | Columns | Constraints |
|---|---|---|
| `clients` | `id`, `name` (200), `slug` (200), `gsc_site_url` (500) null, `ga4_property_id` (32) null, `report_email` (320) null, `created_at` | unique `name`, unique `slug` |
| `gsc_daily_metrics` | `id`, `client_id`, `metric_date`, `query` (1000), `page` (2000), `clicks`, `impressions`, `ctr`, `position` | unique `(client_id, metric_date, query, page)`, FK `clients` cascade |
| `ga4_daily_metrics` | `id`, `client_id`, `metric_date`, `page_path` (2000), `sessions`, `screen_page_views` | unique `(client_id, metric_date, page_path)`, FK `clients` cascade |
| `ga4_period_totals` | `id`, `client_id`, `period_start`, `period_end`, `total_users`, `sessions`, `screen_page_views` | unique `(client_id, period_start, period_end)`, FK `clients` cascade |
| `reports` | `id`, `client_id`, `month` (7), `status` (20), `summary` JSON, `generated_at` | unique `(client_id, month)`, FK `clients` cascade |
| `report_sections` | `id`, `report_id`, `kind` (50), `position`, `payload` JSON | index `(report_id, position)`, FK `reports` cascade |
| `sync_runs` | `id`, `client_id`, `dataset` (50), `range_start`, `range_end`, `status` (20), `rows_fetched`, `error` (2000) null, `started_at`, `finished_at` null | index `(client_id, dataset)`, no FK |
| `deliveries` | `id`, `client_id`, `month` (7), `channel` (20), `status` (20), `target` (500) null, `error` (2000) null, `delivered_at` | index `(client_id, month)`, no FK |

Statuses: sync runs use `running`, `success`, `failed`, `abandoned`. Reports use `complete` and
`partial`. Deliveries use `sent`, `failed`, `skipped`.

## 4. Error handling

| Situation | Raised as | Handled by | Outcome |
|---|---|---|---|
| 429, 500, 502, 503, 504 from Google | `TransientSourceError` | `call_with_retry` | Retry, then the dataset fails, exit `10` |
| 403 with a quota reason | `TransientSourceError` | `call_with_retry` | Same |
| Timeout, connection error | `TransientSourceError` | `call_with_retry` | Same |
| 400, 401, 403 (other), 404 | `PermanentSourceError` | `SyncService` | Dataset fails at once |
| Every applicable dataset failed | none | `PipelineService` | `error` set, no report, exit `20` |
| Missing or invalid Google key | `ConfigError` | `build_container`, CLI | `error: ...`, exit `20` |
| Bad month, future month | `InvalidInputError` | `PipelineService` | `error` set, exit `20`, API `400` |
| Unknown client | `NotFoundError` | pipeline, API handler | exit `20`, API `404` on read routes |
| Duplicate client | `InvalidInputError` | CLI | exit `2` |
| Channel failure or unsafe path | `DeliveryError` | `DeliveryService` | Channel `failed`, others continue, exit `10` |
| Template or data bug | `UndefinedError` | not caught | Propagates, it is a bug |
| Database down | `OperationalError` | not caught | `/health` returns `500` |
| Rate limiter asked for too much | `ValueError` | not caught | Propagates, it is a bug |

## 5. Configuration reference

Prefix `REPORTPILOT_`, except the Google key path.

| Setting | Type | Default |
|---|---|---|
| `database_url` | str | `sqlite:///./reportpilot.db` |
| `source` | `google` or `mock` | `mock` |
| `GOOGLE_APPLICATION_CREDENTIALS` (`google_credentials_path`) | path | none |
| `sync_window_days` | int, 1 to 90 | `7` |
| `request_timeout_s` | float, above 0 | `30.0` |
| `retry_max_attempts` | int, at least 1 | `5` |
| `retry_base_delay_s` | float, above 0 | `1.0` |
| `retry_max_delay_s` | float, above 0 | `60.0` |
| `gsc_queries_per_minute` | int, at least 1 | `600` |
| `output_dir` | path | `./out` |
| `smtp_host`, `smtp_username`, `smtp_from` | str | none |
| `smtp_port` | int | `587` |
| `smtp_password` | secret | none |
| `log_level` | str | `INFO` |

## 6. Tooling and CI

| Target | Command |
|---|---|
| `make sync` | `uv sync --locked` |
| `make lint` | `ruff check` and `ruff format --check` |
| `make typecheck` | `mypy src tests scripts` (strict) |
| `make arch` | `lint-imports` |
| `make docs` | `scripts/check_docs.py`: LLD test table, test counts and documented paths match the code |
| `make test` | `pytest --cov=reportpilot`, `filterwarnings = error` |
| `make check` | all of the above in CI order |
| `make migrate` | `alembic upgrade head` |
| `make bench` | `scripts/benchmark.py`, writes `docs/benchmark.md` |

`filterwarnings = error` means a leaked database connection or any new warning fails the run.
`pythonpath = ["tests"]` lets test files import the shared doubles with `from doubles import ...`.
Workflows: `ci.yml` (Python 3.14 blocking, 3.15 informational) and `monthly-report.yml`.

## 7. Test strategy

16 tests, 77% line coverage. The suite is a lean core: one test per important invariant, not one per
branch. Fixtures live in `tests/conftest.py`: an in memory engine with the full schema, a client, a
query counter, a container factory and a failing GSC source. The doubles behind them (`FailingSource`,
`QueryCounter`) live in `tests/doubles.py`. Rules for changing the suite are in `CLAUDE.md`.

| Folder | File |
|---|---|
| `tests/core/` | `test_resilience.py` |
| `tests/metrics/` | `test_upsert_idempotent.py` |
| `tests/sync/` | `test_sync_service.py` |
| `tests/reports/` | `test_reports.py`, `test_query_count.py` |
| `tests/delivery/` | `test_file_channel.py`, `test_email_channel.py` |
| `tests/pipeline/` | `test_pipeline.py` |
| `tests/` | `test_cli.py`, `test_migrations.py` |

| Area | Test | What it proves |
|---|---|---|
| metrics | `test_same_data_twice_creates_no_duplicates` | Idempotent upsert on the natural key |
| metrics | `test_position_is_impression_weighted` | Average position is weighted, never an average of averages |
| metrics | `test_site_totals_need_an_exact_period_match` | GA4 users are never summed across ranges |
| core | `test_permanent_error_is_not_retried` | Only transient errors are retried |
| core | `test_token_bucket_refuses_requests_larger_than_its_capacity` | The limiter fails fast instead of sleeping forever |
| sync | `test_exhausted_retries_fail_one_dataset_but_not_the_others` | Failure isolation per dataset |
| sync | `test_pages_written_before_a_failure_are_kept` | One transaction per page |
| reports | `test_missing_previous_data_gives_no_change_not_zero` | Missing data is `None`, never a fake zero |
| reports | `test_rendered_report_is_safe_and_position_change_is_labelled` | HTML and Markdown injection is neutralised, position changes are labelled |
| reports | `test_fixed_query_count_does_not_grow_with_the_number_of_reports` | Report listing stays constant in queries |
| delivery | `test_a_symlink_cannot_lead_outside_the_output_directory` | Path traversal and symlink escape |
| delivery | `test_smtp_error_text_never_leaks_into_the_error_message` | No server text or credentials in errors |
| pipeline | `test_happy_path_syncs_reports_and_delivers` | The whole flow: sync, report, deliver |
| pipeline | `test_every_dataset_failing_means_no_report` | No report is better than a misleading one |
| cli | `test_run_all_exit_code_is_the_worst_result` | Worst exit code wins, one crashing client does not stop the others |
| migrations | `test_migrations_are_in_sync_with_the_models` | A model change without a migration fails the build |

Not covered by the lean suite: error status mapping of the Google adapters, pagination boundaries,
CLI option validation, configuration ranges, log redaction, the HTTP routes and mock source details.
The earlier, larger suite stays available in git history.

## 8. Verification log

Run on 2026-12-14 with Python 3.14.6 and the versions in `uv.lock`.

| Check | Result |
|---|---|
| Ruff lint and format | clean |
| `mypy --strict` | 67 files, no issues |
| `import-linter` | 1 contract kept |
| `make docs` | in sync, 16 tests |
| pytest | 16 passed, warnings are errors |
| Coverage | 77%, see section 7 |
| Fresh install, `alembic upgrade head`, README quick start | worked, the report matches the README sample |
| HTTP API smoke run | every route in section 2.11 returned the documented status |
| `actionlint` on both workflows | clean, monthly workflow steps simulated locally |

Fixed in this pass: `tests/conftest.py` and seven tests were missing from the repository, the
pipeline tests used a "today" before the report month, `client import` crashed on a name with no
letters or digits, `uv.lock` and `.github/workflows/` were missing.

Not re-run for the record: `make bench`. A run on a slower shared machine gave lower timings and the
same query counts, see [performance.md](performance.md).
Not verified: live Google and SMTP, GitHub workflow execution, Python 3.15. Python 3.12 is not
supported, because `gsc.py` uses 3.14 only syntax.

## 9. Changes from the original design

| Change | Reason |
|---|---|
| `ga4_period_totals` table, no users column on daily rows | `totalUsers` is not additive |
| `deliveries` keyed by `(client_id, month)` | Keep `delivery` independent from `reports` |
| `bootstrap.py` and `timeutil.py` added | One composition root, one place for month math |
| `POST /runs` and `GET /clients/{id}/reports` | Replace `POST /sync` |
| `httpx2` for tests | Starlette 1.x `TestClient` |
| `load_credentials(path, scopes)` | Least privilege, one scope per Google client |
| Mock seeds per day | Stable numbers across windows |
| `run-all`, `client import`, `client list`, `schedule` commands | Needed by the monthly workflow and self hosting |
| Token bucket capacity at least one, `acquire` guard | The original design could sleep forever under 60 requests per minute |
| `populate_by_name` on settings | A field with an alias was silently ignored when set by name |
| Logger resolves `stderr` at call time, CLI disposes its engine | Closed stream crash, and a Python 3.14 resource warning |
| Comparison table shows CTR as a percentage | Consistency with the overview |
| Monthly workflow keeps the database as an artifact | Actions cache eviction |
| `client import` validates every slug before writing | A bad name crashed the import halfway |
| `scripts/check_docs.py` in `make check` | Docs had drifted from the test suite |

## 10. Known limitations

1. Google Search Console excludes anonymized queries.
2. Two concurrent runs for one client can mislabel a run as abandoned.
3. The `sync` window and the report month are separate concepts, a short window never fills a month.
4. GA4 can return an `(other)` row when a report has too many unique values.
5. SQLite allows one writer, and the upsert uses the SQLite dialect.
6. Audit tables have no foreign keys, so rows can reference deleted clients on purpose.
7. Timestamps are naive UTC.
8. Live Google, SMTP and the GitHub workflows have not been run.
