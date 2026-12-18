# Contributing

Issues, suggestions, and pull requests are welcome. Keep changes focused and run
checks relevant to the area you change. Cloud accounts and station hardware are
not required for documentation or sample-site contributions.

Before adding a feature, check which code, tests, configuration and documentation
it replaces. Remove obsolete paths in the same change when safe.

## Validation

Run `bin/ci` for the full suite. Use Python 3.11+ with uv, Node.js 22.7+,
Chrome or Chromium for browser tests, and OpenTofu 1.9+. See
[testing guidelines](AGENTS.md#testing-and-validation) before adding tests.

- **Python** — Run `uv run --locked ruff check .`, `uv run --locked ruff format --check .`
  and `uv run --locked --group station pytest -q`. Tests use isolated archives.
- **Website** — Run `bin/build-site` before `node --test tests/test_*.mjs`.
  Check [local previews](site/README.md) on desktop and mobile. Keep samples labeled.
- **Hosting** — `bin/check-infra` checks formatting and validates both environments
  without accessing state. Provider downloads need network access. Do not
  plan or apply infrastructure during an ordinary contribution.

## Releases

Maintainers run **Actions → Create release → Run workflow**, selecting `main` and
providing a nickname. The workflow validates that commit, then publishes a GitHub
release with generated notes. Tags use the UTC date, `vYYYY.MM.DD-N`: the first
release of a day is `-0`, and later releases increment the largest existing suffix.
The nickname appears in the release title. No additional publishing token is needed.
