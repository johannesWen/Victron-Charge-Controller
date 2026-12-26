# Bind one controller directly to one GX

## Status

Accepted

## Context

[Issue #214](https://github.com/johannesWen/Victron-Charge-Controller/issues/214)
describes the cost of mapping entities from another integration. Permanent
and temporary setpoints were easy to confuse. A disconnected broker could
leave the operator without a clear account of the last setting. Existing
schedules and totals still had to survive conversion.

## Decision

Bind the entry to the reviewed local installation and service instances.
Use [native reports](../integration/gx-transport.md) for GX evidence and a
single [control owner](../integration/gx-control.md) for setting writes.
Preserve separate external HA inputs where configured. Upgrade through the
[existing entry](../integration/configuration-and-migration.md) and require
a deliberate resume.

## Consequences

The [initial read-only PR](https://github.com/johannesWen/Victron-Charge-Controller/pull/226)
was an intermediate step. [Guarded writes](https://github.com/johannesWen/Victron-Charge-Controller/pull/231)
brought responsibility for freshness, trust and competing control into this
integration. GX mirror entities can be disabled. Editing an HA mirror must
never redirect an outstanding cleanup operation.

## Verification

Trace [migration tests](../../tests/test_gx_migration.py),
[telemetry with disabled mirrors](../../tests/test_gx_telemetry.py) and the
[upgrade rehearsal](../../dev/gx/rehearsal.md).
