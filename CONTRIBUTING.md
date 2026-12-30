# Contributing to Nanolayer

Thanks for your interest in contributing!

## Development Setup

See [docs/architecture.md](docs/architecture.md) for an overview of the repository layout, installer architecture, test tiers, and CI/CD workflows.

Use the included `.devcontainer` or a Linux environment with Python 3.12+:

```shell
python3 -m pip install -e ".[dev]"
```

## Checks Before Opening a Pull Request

Run the static checks and offline unit tests locally:

```shell
ruff check nanolayer tests
mypy nanolayer tests
python3 -m pytest -m "not (integration or packaging or binary)" -v
```

If your changes touch installers, container behavior, or packaging, run the relevant suites (requires Docker and `@devcontainers/cli`):

```shell
python3 -m pytest -m integration -v
python3 -m pytest -m packaging -v tests/test_packaging.py
```

## Pull Requests

- Keep changes focused and include or update tests where appropriate.
- Follow the existing code style (`ruff` / `mypy` clean).
- Fill out the pull request template with a brief summary and the tests you ran.
