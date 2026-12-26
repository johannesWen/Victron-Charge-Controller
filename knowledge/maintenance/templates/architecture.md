# Architecture template

Use this for a path spanning several components. Pick a single event and
label what each step can prove. Link the owning domain rule and decision
rather than restating thresholds or the development setup.

````markdown
# Name of interaction

Read this when … . Identify the trigger and the observable result.

## Data flow

```mermaid
flowchart LR
    Input[Trigger] --> Owner[State owner]
    Owner --> Output[Observable result]
    Owner -.-> Evidence[Passive observer]
```

Explain what the diagram omits. Name the responsible modules and callbacks.
Identify asynchronous boundaries where newer state can supersede earlier work.

## Failure and recovery

Trace a missing input, timeout or restart. Identify state that survives,
the component that validates it and any actions that must remain blocked.

## Verification

Link the focused test of the boundary and the scenario that exercises the
complete path. State what a passing test cannot establish.
````
