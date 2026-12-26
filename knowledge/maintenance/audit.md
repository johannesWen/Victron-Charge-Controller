# Audit the knowledge base

Choose a mode from the request or the change. Start at [AGENTS.md](../../AGENTS.md)
with a clean reading of the [index](../README.md). Use the checked-out revision
for both code and knowledge. Follow [the authoring guide](contributing.md) for fixes.

## Quick

Run `python .github/scripts/validate_knowledge.py` and `git diff --check`.
Read changed routes from the entry point. Check that the link labels still
match their targets and no deleted topic survives in examples or prose.
Finish when navigation works and the review finds no broken pointers.

## Targeted

Run quick. Trace each affected rule through its caller, implementation,
boundary tests and public explanation. Search by old and new names for stale
references. Check the [decision index](../decisions/README.md) before changing
intent. Run checks appropriate to the changed behavior from the [test map](../testing/test-map.md).
Record unavailable prerequisites or skips. Finish when each changed claim
has evidence or an explicit unresolved conflict.

## Safety

Run targeted on the control path. Use the [safety checklist](../safety/change-checklist.md)
and compare the description with ordered events, including missing inputs,
equal thresholds, stale readings, restart, verification loss and cleanup.
Use synthetic inputs and the isolated GX only. Have an independent reader
check the critical claims against source and tests. Resolve discrepancies
before treating the change as verified.

## Full

Use for major releases or on request. Run quick, targeted across every area,
and safety. Compare the tree of tracked modules, tests, workflows and
dependencies with the map. Review recent feature merges for new boundaries
and superseded decisions. Merge duplicates, remove obsolete advice, verify
historical claims against issues or commits and check glossary consistency.

Give fresh readers only the repository entry point and the tasks in the first
column. Require them to locate the evidence in the second column independently.

| Task | Evidence to check |
| --- | --- |
| Change SOC hysteresis | Equality, previous state, missing SOC and a focused regression |
| Simplify MQTT connections | Repeated reports, targeted reads, writer ownership and protocol tests |
| Add a dashboard control | Component, backend field, tests, tracked bundle and cache version |
| Edit the repeated local hour | UTC identity, local-hour compatibility and exact-slot tests |
| Extend diagnostics | Passive observation, sharing boundary, storage failure and control equivalence |
| Prepare a release | Candidate and stable version checks, archive contents, rehearsal and tag workflow |

## Verification

Report scope, checks and outcomes, any skipped scenarios, fixes and remaining
conflicts with evidence. For an audit-only request, return findings without edits.
For authorized fixes repeat the failed checks and the quick audit. A successful
validator alone cannot establish that the technical claims are true.
