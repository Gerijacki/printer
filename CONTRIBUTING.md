# Contributing

1. Fork and create a branch.
2. `pip install -r requirements-dev.txt`
3. Make your change, add tests, and run `ruff check .`, `ruff format .` and `pytest`.
4. Open a pull request describing what and why.

Never commit secrets (`.env`, API keys, printer serials). Keep the project focused: a simple, secure
HTTP print service for thermal printers.
