# Architecture decision records

Use these records when a simplification would remove an existing boundary.
They reconstruct adopted choices from requirements, implementation and tests.
A historical PR can describe a migration stage that has since ended.

| Decision | Question |
| --- | --- |
| [0001 · Direct GX integration](0001-native-gx-mqtt.md) | Why does the controller bind its own installation? |
| [0002 · Independent reader](0002-independent-mqtt-reader.md) | Why keep two connections and one writer? |
| [0003 · Passive diagnostics](0003-passive-diagnostics.md) | Why capture transitions outside the control path? |
| [0004 · UTC schedule intervals](0004-utc-schedule-intervals.md) | Why keep exact instants and local-hour operations? |

Use the [decision template](../maintenance/templates/decision.md) for a new
choice with durable consequences. Add the next number, link the owning topic,
and retain any superseded decision with links in both directions. Use Git
history for routine implementation changes.
