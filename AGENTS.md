# Repository agent instructions

## GitHub pull request labels

When opening or updating a PR, read the current labels on every issue the PR
addresses. Add any missing issue labels to the PR, preserve its existing labels,
and verify on GitHub that the PR includes every inherited label.

## Repository context and validation

- Home Assistant integration: `custom_components/victron_charge_control/`.
  Use the `ha-integration-knowledge` skill for integration work when available.
- Dashboard card: `frontend/src/`; reuse existing Lit components and patterns.
- Python tests: `tests/`. CI uses Python 3.14 and `requirements-dev.txt`;
  run focused tests during development and
  `pytest --cov=custom_components --cov-report=xml --cov-report=term`
  for integration-wide changes.
- Frontend checks, from `frontend/`: `npm test` and `npm run build`.
  The build writes the bundled card into the integration's `static/` directory;
  coordinate ownership of that generated file as well as its sources.
- CI and release validation: `.github/workflows/` and `.github/scripts/`.
  Match checks to the changed behavior; documentation-only edits need diff review,
  not application test runs.
- Preserve SOC protection, hysteresis, grid setpoint limits, watchdog behavior,
  and restored schedules. Exercise affected boundaries and unavailable-sensor
  paths in tests; do not validate by operating live battery/grid hardware.
- Prefer the smallest complete change. Reuse existing helpers and dependencies;
  avoid speculative abstractions and unrelated cleanup.
