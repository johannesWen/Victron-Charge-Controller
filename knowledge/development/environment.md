# Development environments and conventions

Use this page when choosing setup instructions or reviewing a dependency
change. The [developer guide](../../dev/README.md) contains both current GX
instructions and historical v2 recipes. Pick the environment by task.

| Task | Start with | Watch for |
| --- | --- | --- |
| HA integration | Python 3.14 and [requirements-dev.txt](../../requirements-dev.txt) in an isolated environment | Some tests need a native broker even though the integration is Python. See [fixtures](../testing/strategy.md). |
| Protocol behavior | [Disposable GX simulator](../testing/gx-simulator.md) | The protocol suite has its own [requirements](../../dev/gx/requirements.txt) and pytest configuration. Use loopback only. |
| Card | Node 20, `npm ci` in [frontend](../../frontend/package.json) | Follow the [Lit view patterns](../frontend/architecture.md). A production Rollup build changes the tracked integration bundle. |
| Operator guides | [Docs dependencies](../../requirements-docs.txt) and [Zensical navigation](../../zensical.toml) | Run `zensical build --clean --strict` for site changes. The [Pages workflow](../../.github/workflows/docs.yml) uses its own Python environment. |
| Knowledge only | Python standard library | Run the [knowledge validator](../../.github/scripts/validate_knowledge.py) and [review the diff](../maintenance/audit.md). |

The old devcontainer bootstrap submits v2 entity mappings. Use the
[upgrade rehearsal](../../dev/gx/rehearsal.md) for v3 migration work.
Keep local credentials, real recordings and production HA configurations
out of examples, fixtures and archives.

## Dependency changes

- [manifest.json](../../custom_components/victron_charge_control/manifest.json)
  governs runtime requirements, integration dependencies and discovery.
  The HA test pin lives in requirements-dev.txt. Check the
  [HACS minimum](../../hacs.json) when changing supported HA versions.
- For MQTT libraries compare the minimum, HA-constrained, Core GX coexistence
  and standalone resolutions in the [compatibility matrix](../../dev/gx/compatibility.md).
  The most recent standalone result alone says little about coexistence with
  HA Core. Preserve attribution when updating adapted files.
- Keep card changes in [frontend/src](../../frontend/src/) and update the
  [npm lockfile](../../frontend/package-lock.json) with dependency edits.
  Check which bundle the integration serves before diagnosing a stale UI.

## Verification

Follow the [test map](../testing/test-map.md) and [CI checks](ci-and-release.md).
When a workflow changes, exercise its local command and inspect triggers,
permissions and artifact paths. For knowledge-only changes review the
navigation and evidence, without starting Home Assistant.
