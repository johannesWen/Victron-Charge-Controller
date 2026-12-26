# Capture historical evidence without changing control

## Status

Accepted

## Context

[Issue #242](https://github.com/johannesWen/Victron-Charge-Controller/issues/242)
describes incidents that current status cannot explain. Two visits to the
same SOC can have different latch history. A later report can overwrite a
short-lived failure before the next periodic sample.

## Decision

Capture [actual policy state](../../custom_components/victron_charge_control/recorded_decisions.py)
and [GX transitions](../../custom_components/victron_charge_control/gx_trace.py)
at their source, alongside periodic measurements. Keep recording opt-in and
bounded. Separate [storage](../diagnostics/storage-and-recovery.md) and
[filtered investigation](../diagnostics/export-and-privacy.md) from dispatch.
Use recorded evidence when exporting a past event.

## Consequences

Missing observations must remain visible as gaps. Filling from live state
or recomputing a past decision would change the evidence. A stalled export
or writer must leave GX timing and command order intact. Even a filtered
archive can reveal household activity.

## Verification

Compare [the control equivalence test](../../tests/test_diagnostics_control.py)
across five modes and inspect [recorded decisions](../../tests/test_recorded_decisions.py).
[Release checks](../../dev/gx/diagnostics-validation.md) describe measured
results and their simulator limits.
