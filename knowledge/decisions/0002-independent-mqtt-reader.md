# Keep a separate observer beside the single GX writer

## Status

Accepted

## Context

[Issue #215](https://github.com/johannesWen/Victron-Charge-Controller/issues/215)
required the smallest setup that could distinguish receipt, change and
invalidation. In the [protocol experiment](../../dev/gx/evidence.md) the Hub
callback omitted a second equal SOC report, malformed data and removal. Even
zero update delay did not recover those events. The tested public Hub API
also lacked the required targeted read.

## Decision

Use the Hub for keepalives and setting writes. Pair it with a Paho observer
with a distinct client ID, the same trust boundary and a verified installation.
The observer subscribes to notifications and can request targeted reads.
See [session wiring](../../custom_components/victron_charge_control/victron/client.py)
and [observation timing](../integration/gx-transport.md).

## Consequences

The [command verifier](../../custom_components/victron_charge_control/victron/commands.py)
can use a fresh equal report. Both channels must remain healthy in one
generation. A response carries no command ID, so a delayed notification and
a read response can be indistinguishable. A matching value establishes only
what was observed.

## Verification

Before consolidating connections, demonstrate the same receipt sequence,
read capability, single writer, failure isolation and reconnect behavior
in [protocol](../../dev/gx/tests/test_protocol.py) and
[session](../../dev/gx/tests/test_session.py) tests.
