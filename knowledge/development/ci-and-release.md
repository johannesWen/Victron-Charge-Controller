# CI and release preparation

Read this when a check fails or when preparing a candidate or stable release.
A green PR and a published tag exercise different paths. Work from the reviewed
checkout and keep release publication separate from local verification.

## What runs where

| Workflow | Scope |
| --- | --- |
| [CI](../../.github/workflows/ci.yml) | Calls [hassfest and HACS](../../.github/workflows/hacs.yml) and [Python tests](../../.github/workflows/tests.yml), including the exact v2 coverage baseline. Builds the card, compares it with HEAD and checks both candidate and stable ZIPs. |
| [GX simulator](../../.github/workflows/gx.yml) | Runs the isolated protocol suite for selected paths or manually. Root pytest discovery alone misses it. |
| [Knowledge](../../.github/workflows/knowledge.yml) | All PRs, pushes to main and manual runs. A source rename can invalidate knowledge even with no Markdown diff. |
| [Pages](../../.github/workflows/docs.yml) | Strict operator site build. Changes to knowledge alone do not trigger deployment on push. |
| [Release Drafter](../../.github/workflows/release-drafter.yml) | Updates drafts and handles the separate upload job for a pushed version tag. [Label configuration](../../.github/release-drafter.yml) drives categories and version increments. Follow [PR label rules](../../AGENTS.md). |

## Python test runtime

The [test job](../../.github/workflows/tests.yml) runs four pytest-xdist
workers on one runner. With `--dist worksteal`, idle workers take pending
tests from busy workers. This spreads the slower [GX loopback tests](../testing/gx-simulator.md)
across processes while keeping each test's broker and HA configuration isolated.
pytest-cov combines coverage before the job compares the line counts in
`coverage.xml` with the v2 baseline.

To reproduce the job, use the [HA test environment](../../dev/README.md#test-v3-with-a-simulated-gx)
and run the workflow's pytest command from the root. Check the slowest
durations and any skips. Omit `-n 4 --dist worksteal` for a serial comparison.

## Prepare a checkout

1. Check the [manifest version](../../custom_components/victron_charge_control/manifest.json)
   against the intended `vX.Y.Z` or `vX.Y.Z-rc.N` tag. Both use the same base
   version. The upload workflow checks the triggering commit. If a previous
   full release exists and `frontend/` has changed, it rejects an unchanged
   manifest version. Check numerical advancement separately.
   The [card URL](../frontend/architecture.md) also changes with bundle content.
2. Run the card tests and production build. Commit the tracked bundle with
   its sources. Rebuilding the reviewed commit must leave it unchanged.
3. Run the applicable [tests](../testing/test-map.md) and
   [full knowledge audit](../maintenance/audit.md). Review the
   [diagnostics release scenarios](../../dev/gx/diagnostics-validation.md)
   when recording, export or control timing changed.
4. Exercise both archive names below. [The packager](../../.github/scripts/package_release.py)
   requires tracked integration files and the root license to match HEAD.
   It checks allowed paths and notices, generates `build.json` with tag and
   commit, and validates the archive against the checkout. The archive has
   integration files at its root. Keep the [HACS filename](../../hacs.json).
5. Follow the [isolated rehearsal](../../dev/gx/rehearsal.md) for fresh setup,
   upgrade, stop, rollback and downloaded release checks. Older successful
   runs describe the cited build only. A simulator cannot establish actual power.
   The [rehearsal script](../../dev/gx/rehearse_upgrade.py) requires a local
   `v2.5.0` baseline and pins `RELEASE_VERSION` to `3.0.0`. Review the version
   and migration assumptions before applying it to later releases.

The upload job uses `gh release upload` with `--clobber` on the triggering
tag. Before a release, verify that the matching release exists and that
replacing any existing asset is intended.

## Verification

Run the following from the root with an empty disposable directory in
`OUT`. The packager replaces the requested output file.

```sh
version=$(jq -r .version custom_components/victron_charge_control/manifest.json)
for tag in "v${version}-rc.0" "v${version}"; do
  python .github/scripts/package_release.py --tag "$tag" --archive "${OUT:?}/$tag.zip" || exit 1
done
```

For packaging edits run `python -m pytest -q tests/test_release_package.py tests/test_release_workflow.py`.
[Package tests](../../tests/test_release_package.py) cover contents and provenance.
[Workflow tests](../../tests/test_release_workflow.py) guard against uploading
to a later draft tag. To verify an existing archive, use `--verify-only` with
the exact tag and matching source checkout as in the rehearsal.
