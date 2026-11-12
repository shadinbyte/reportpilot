# Working on ReportPilot

Rules for AI coding assistants and humans alike. Read this before touching tests or docs.

## Commands

```bash
uv sync --locked      # install exactly what uv.lock pins
make check            # lint, mypy --strict, import contract, docs check, tests
make docs             # only the docs check
```

`make check` must pass before every commit.

## Tests

The suite is a lean core of 16 tests, one per important invariant. The full list, with what each
test proves, is the table in `docs/LLD.md` section 7. That table is the contract.

- Do not add, rename or delete a test without asking first. If a new invariant needs a test, propose
  it with one sentence on what it proves, then update the LLD table in the same change.
- One test file per feature: `tests/<feature>/test_<topic>.py`. Do not create a second file for a
  feature that already has one.
- Shared fixtures live in `tests/conftest.py`, shared test doubles in `tests/doubles.py`. Do not copy
  them into test files.
- When a test fails, find out why before changing anything. Say whether the bug is in the code or in
  the test, and fix that one place. Never delete a failing test and write a new one in its place.
- Tests never sleep in real time and never touch the network. Inject `sleep`, `clock` and sources.

## Docs

- `README.md` is the summary. `docs/HLD.md`, `docs/LLD.md` and `docs/decisions.md` hold the detail.
  Link to the detail instead of repeating it.
- Any change to tests, commands, settings, file layout or exit codes updates the docs in the same
  commit. `make docs` fails when the LLD test table, the test counts or a documented file path no
  longer match the code.
- Exact dependency versions live in `uv.lock`. Do not copy them into prose.
- Benchmark numbers come from `make bench` only. Never type a timing by hand.

## Code

- Follow the layering in `docs/HLD.md` section 3. `import-linter` enforces it.
- Match the existing style: Ruff, line length 100, a short plain comment above a step only when the
  reason is not obvious.
