for backend, use uv for dependency management. a few useful commands:

- `uv sync` - install dependencies
- `uv add <PACKAGE-NAME>`
- `uv run python <PYTHON-FILE>`
- `uv run pytest` - the whole suite
- `uv run pytest tests/test_home.py` - one test file

## Workflow rules

- Dependencies are added in `pyproject.toml`. Do not add one without
  asking
- code must follow SOLID best practices (single responsibility, open/closed, Liskov substitution, interface segregation, dependency inversion)

Documents

- `docs/process.md` - how work is organized
- `docs/tasks.md` - shared conventions for all tasks (the tasks themselves are GitHub issues)
- Before writing tests, read `docs/testing-guidelines.md`
- For anything touching the UI, read `docs/design-system.md`
