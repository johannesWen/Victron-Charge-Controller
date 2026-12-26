# Repository agent instructions

## Start here for every task

1. Read the [knowledge index](knowledge/README.md). Pick the route for the
   task or file and load only the relevant topics. Follow links into the
   implementation, callers and tests before relying on a description.
2. Before changing SOC, setpoints, scheduling, persisted control state, sensor
   validity, GX communication or control timing, read the
   [invariants](knowledge/safety/invariants.md),
   [failure modes](knowledge/safety/failure-modes.md) and
   [change checklist](knowledge/safety/change-checklist.md).
3. Check intent against the applicable requirements, decisions and boundary
   tests. When sources disagree, investigate the discrepancy. Report unresolved
   conflicts and avoid encoding a suspected defect as the intended rule.
4. Make the smallest complete change, check affected callers and run the
   relevant validation below. Keep all hardware tests on isolated simulators.

## Keep knowledge current

- Every agent assesses knowledge impact before finishing. For features, changes
  to rules, interfaces, persistence, dependencies, tests, builds or releases,
  update affected topics and links in the same change. Check moved paths on
  refactors and remove obsolete guidance when removing features.
- Use the [authoring guide](knowledge/maintenance/contributing.md) for new
  decisions and recurring pitfalls. Prefer updating a single existing source.
  Correct stale claims you encounter, consolidate duplication and keep
  historical decisions linked to their successors.
- Run `python .github/scripts/validate_knowledge.py` after knowledge, entry
  point or linked path changes. Review the diff for accuracy. Use the
  [audit procedure](knowledge/maintenance/audit.md) for deeper checks.
- Have another agent verify safety-critical guidance against the code and
  boundary tests. Resolve discrepancies before calling the guidance verified.
- Include **Knowledge impact** in the handoff or PR description. Name updated
  topics and why they changed, or give a short reason no update was needed.
  For read-only work, report any gaps without editing files.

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
