# Contributing to Historecon

Thank you for helping improve explainable industrial time-series diagnostics.

## Getting started

Fork the repository, clone your fork, and create a branch for your change.

```bash
python -m venv .venv
# Activate the virtual environment for your operating system.
python -m pip install -e ".[dev,pandas]"
pytest
```

The core library must remain usable without optional dependencies. For PostgreSQL integration work, install the optional `postgres` extra and configure `HISTORECON_TEST_DATABASE_URL` to point to a disposable PostgreSQL test database. Never use production credentials or databases for integration tests.

## Reporting issues

Please include:

- Historecon and Python versions, operating system, and optional dependencies.
- A small synthetic or anonymized observation sample.
- Relevant diagnostic configuration and source status mappings.
- Expected behavior, actual behavior, and reproducible steps.

Do not submit employer-owned datasets, plant tag identifiers, credentials, webhook URLs, or other confidential information. Use synthetic examples where possible.

## Pull requests

Keep each change focused. Add regression tests for bug fixes and update examples when public behavior changes. Describe the motivation, implementation, validation performed, and known limitations in the PR.

For statistical diagnostics, explain assumptions, representative historical coverage, and potential false-positive scenarios. Diagnostic evidence is not proof of physical root cause or a substitute for process safety procedures.

Run `pytest` before opening a PR. For packaging changes, also run:

```bash
python -m build
python -m twine check --strict dist/*
```

Changes are reviewed for compatibility, correctness, and clear documentation. See [deployment guidance](docs/deployment.md) for persistence and delivery guarantees.

Contributions are licensed under the repository's [MIT license](LICENSE).
