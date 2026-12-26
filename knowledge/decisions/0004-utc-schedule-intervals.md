# Preserve price intervals as UTC instants

## Status

Accepted

## Context

[PR #132](https://github.com/johannesWen/Victron-Charge-Controller/pull/132)
added quarter-hour prices alongside hourly feeds. Averaging to an hour loses
the actual selectable price periods. Existing hourly actions, blocked hours,
fixed plans and stored schedules still needed local-clock semantics.

## Decision

[Schedule slots](../../custom_components/victron_charge_control/schedule.py)
use half-open UTC intervals. Spend a duration budget on whole source periods.
Translate recurring hours and compatibility actions at the local-time boundary.
Use a timestamp with offset for a single priced segment. See
[scheduling](../domain/scheduling.md) and the [action contracts](../../docs/reference/actions.md).

## Consequences

The two occurrences of a repeated local hour have distinct instants.
An hour edit can affect both, whereas a single-slot edit can select one
occurrence. A missing spring hour contributes no interval. Preserve this
distinction through storage and the [Plan picker](../frontend/backend-interfaces.md).

## Verification

Check `test_exact_fallback_occurrences_are_independently_editable` and the
stored-plan migration cases in [interval tests](../../tests/test_price_intervals.py).
Verify picker payloads and labels in [card tests](../../frontend/test/solar-card.test.mjs).
