# Maintain project knowledge

Use this guide when a change alters an agent's next decision. Write in English.
A useful entry answers what to preserve, where to work and how to verify it.

## Pick the source

| Change | Update in the same PR |
| --- | --- |
| New feature, removed feature or changed dependency | Entry route, component owner, affected interfaces and evidence. Remove obsolete paths. |
| Changed rule or failure behavior | Domain topic, affected safety checks and test map. Include equality, missing data and restart behavior when relevant. |
| Architectural trade-off with lasting consequences | [Decision](templates/decision.md), [decision index](../decisions/README.md) and the affected topic. |
| Reproducible mistake with a transferable lesson | [Pitfall](templates/pitfall.md) in the [collection](../pitfalls/README.md) or next to its owning rule. |
| Refactor, changed fixtures, CI or release | Check callers, links, symbols and runnable commands. Keep setup recipes in [dev](../../dev/README.md). |
| Operator-facing behavior | Update the [user guide](../../docs/index.md) and link it where the agent needs context. |

Use the [topic template](templates/topic.md) for a new subject or the
[architecture template](templates/architecture.md) for a cross-component flow.
Extend the owner of a rule and link it from other subjects. Keep session notes, dated
status reports, task lists, private traces and generated inventories out of the tree.
Git records authors and edits. Keep versions only when compatibility depends on them.

## Check the evidence

1. Trace the implementation, caller and boundary test. Link them with relative
   inline Markdown links. Name the symbol or test in prose when a file is large.
   Use named headings or paths instead of line numbers. Link issue or PR evidence
   for motivation. A merged change alone rarely explains rejected alternatives.
2. Distinguish intended behavior from observed behavior. When they disagree,
   inspect the requirement, regression and history. For example, a test that
   releases at equality could itself violate a strict SOC rule. Report unresolved
   conflicts with paths, impact and the remaining decision.
3. Add a route from the [index](../README.md) or an indexed topic. Avoid parallel
   explanations. Split a long document when two readers would take different paths.
   Aim for roughly 100–250 lines per broad topic, 30–80 per ADR and 10–30 per
   pitfall. Prefer shorter complete explanations to padding.

## Verification

Run `python .github/scripts/validate_knowledge.py` from the root and review
`git diff --check` plus the full diff, including newly added files. Use
[the audit modes](audit.md) to check semantics. The [validator](../../.github/scripts/validate_knowledge.py)
checks the entry point, headings, reachability, local links and ADR records.
Use single-line inline links with relative paths and simple Markdown heading
anchors. Keep templates as fenced examples. The checker works offline. It
does not validate remote URLs, raw HTML or the meaning of a linked test.

Report **Knowledge impact** with changed topics and why, or a specific reason
the existing guidance still applies. For example, “Updated the scheduling guide
and test map because local-hour edits now affect a different interval.”
