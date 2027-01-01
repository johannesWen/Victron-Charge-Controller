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

## Preview the upgrade notes

The [shared template](../../.github/release-drafter.yml) puts the v2 upgrade
steps before the changelog. Keep them there through publication of v3.0.0.
The [workflow](../../.github/workflows/release-drafter.yml) regenerates the
full draft and copies its body to the candidate. A manual addition to
either draft can disappear on the next update.

1. Preview both tags without publishing. For an offline check use the
   [Release Drafter API](https://github.com/release-drafter/release-drafter/tree/v8.0.0/packages/release-drafter#programmatic-api)
   matching the pinned action. Version 8.0.0 requires Node 24.16.0 or later.
   Load the local configuration, supply a read-only
   adapter with the last v2 release, latest candidate and representative changes
   including a `version-major` label. Use `dryRun: true` and `publish: false`.
2. Check the full tag against the manifest and the candidate against the
   next RC number. Repeat with existing drafts and another change. In a local
   rehearsal, replace `gh` with a recording stub for the workflow's version
   and copy steps. Compare the candidate body to the full body byte for byte.
3. Check both rendered drafts for the [compatibility and single-writer rules](../../docs/getting-started/installation.md),
   v2 restart and verified Off before backup, Recorder and external data,
   [in-place Repairs and deliberate activation](../../docs/getting-started/migration.md),
   and [rollback isolation](../integration/configuration-and-migration.md#keep-rollback-safe).
   Open the v3 links against the reviewed checkout and the v2 guide at
   `v2.5.0`. After the automatic draft update, check the actual draft bodies
   again before publication.

## Switch the guides at the stable release

During testing keep v2 stable and v3 marked as a candidate. At the v3.0.0
stable release, use the following wording and retain the tagged v2 links.

| Location | Wording for publication |
| --- | --- |
| [README](../../README.md) and [site home](../../docs/index.md) | “v3.0.0 is stable and connects directly to one local GX over MQTT. Upgrading from v2? Back up first and keep the existing entry.” Change “Candidate prerequisites” to “v3 prerequisites”. |
| [Site title and navigation](../../zensical.toml) | “Victron Charge Controller · v3.0.0” and “v2.5.0 guide”. |
| [Installation](../../docs/getting-started/installation.md) | “Install v3.0.0 from GitHub Releases.” Replace the RC selector with the published tag. Keep the compatibility table and simulator limits. |
| [Migration](../../docs/getting-started/migration.md) and [dashboard](../../docs/dashboard-card.md) | “This guide covers v3.0.0. Still running v2? See the v2.5.0 guide.” Keep the backup, rollback and card links. |

Run `zensical build --clean --strict` and check links, headings and images.
After v3.0.0 is published, retire the transition notice from the template
before drafting a different release. Keep the upgrade and rollback guide.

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
