# Testing guidelines

## Running

- `uv run pytest` runs the whole suite, `uv run pytest tests/test_x.py` one file
- `uv run ruff check` must pass too
- Tests pass on a fresh clone with no network and no `data/` directory

## Layout and naming

- `tests/` mirrors `src/screener/`: module `a/b.py` is tested in `tests/a/test_b.py`
- Test name states the behaviour: `test_<what>_<condition>_<result>`
- One test checks one behaviour. Tests do not depend on run order

## What to test

- Every task ships its own tests (`docs/tasks.md`)
- Every acceptance criterion has at least one test
- Boundaries: exactly at the threshold, one step below, one step above
- Negative cases: empty, malformed or unknown input never passes a mandatory filter
- Use `pytest.mark.parametrize` for combinations and threshold tables

## Determinism

- No `now()`, unseeded randomness or local-timezone dependence. Pass dates and seeds explicitly
- Synthetic data comes only from the generator (task 5) and carries `synthetic=True`
- Expected values are computed by hand and explained in a comment, never copied from the code's own output

## Isolation

- No network and no yfinance calls. Inject a fake HTTP client or fetch function
- Write files only under `tmp_path`. Never write to or read from `data/`
- Fixtures live in `tests/fixtures/`, small and hand-made

## Domain rules

- No look-ahead: a result for date t is identical when later data is appended (helper: `tests/lookahead.py`)
- No silent gap filling: missing values stay `NaN`, never interpolated
- Unknown or invalid input fails the check, it does not pass

## Do not

- Mock the project's own functions. Mock only boundaries (network, disk, clock)
- Use `skip` or `xfail` without a link to an issue
- Write a test without an assertion on a concrete value ("did not raise" is not enough)

## Done

- `uv run pytest` green, `uv run ruff check` clean, `git status` clean afterwards
