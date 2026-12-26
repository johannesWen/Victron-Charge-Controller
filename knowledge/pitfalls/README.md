# Known pitfalls

Check this list when an apparently harmless simplification changes behavior.
Each entry links to the rule and a way to expose the mistake.

## Collapse equal reports into changes

A constant SOC can be fresh. A cache emitting changed values alone can make it
appear silent. Updating freshness on every unrelated MQTT message can instead
hide a missing SOC. Preserve per-role receipt times in
[metrics](../../custom_components/victron_charge_control/victron/metrics.py).
Compare the [reader experiment](../decisions/0002-independent-mqtt-reader.md)
with the busy transport case in [watchdog tests](../../tests/test_gx_control.py).

## Start a hysteresis regression at the final SOC

A single reading of 20.1% omits which threshold was crossed. The
[worked example](../../docs/reference/diagnostics-regression.md) shows the
different targets on either side of Min SOC. Start above release, cross the
cutoff and test equality on the way back. Compare the latch in
[recorded decisions](../../tests/test_recorded_decisions.py) with
[independent replay](../../tests/test_gx_replay.py).

## Rebuild recovery intent from the current deficit

A restart between the start threshold and target can interrupt recovery.
Inferring intent from SOC alone also risks resuming an operator cancellation.
[PR #201](https://github.com/johannesWen/Victron-Charge-Controller/pull/201)
records the distinction. Check [restoration order](../architecture/state-and-persistence.md)
and [cancellation tests](../../tests/test_soc_recovery.py) against the current
[recovery rules](../domain/soc-recovery.md).

## Treat a display hour as a slot identifier

At the autumn clock change, matching date and hour can change two periods.
Preserve the exact timestamp sent by the picker. Compare whole-hour and
single-slot calls in [the interval tests](../../tests/test_price_intervals.py)
and [the decision](../decisions/0004-utc-schedule-intervals.md).

## Skip the tracked card because static files are ignored

The comment in [.gitignore](../../.gitignore) can mislead readers. Git already
tracks the bundle and [CI](../../.github/workflows/ci.yml) compares its bytes
with a fresh build. Follow [card build guidance](../frontend/architecture.md)
and check [release requirements](../development/ci-and-release.md).
