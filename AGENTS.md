for backend, use uv for dependency management. a few useful commands:

uv sync
uv add <PACKAGE-NAME>
uv run python <PYTHON-FILE>

regularly commit code to git

## Workflow rules

- each task is done in a new session and a separate git branch (branch off main, one task = one branch)
- code must follow SOLID best practices (single responsibility, open/closed, Liskov substitution, interface segregation, dependency inversion)
