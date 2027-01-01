# v3 upgrade and safety rehearsal for #223

On 2026-12-25 the candidate and stable ZIPs both passed the simulated upgrade
and rollback. The broker saw **no active RAM request before Idle matched**
and **no cleanup under Dynamic ESS**. The soak completed 30 cycles without
an unexpected write. The GX and HA fixtures used loopback only.

## Reproduce

Use the [HA test environment](../README.md#test-v3-with-a-simulated-gx) with
Git tag `v2.5.0` available locally. Run from the repository root with the
component and tracked card matching HEAD. No existing HA data, GX address
or broker configuration is needed. The default soak uses two cycles.

```bash
python -m dev.gx.rehearse_upgrade
python -m pytest -q tests/test_gx_{flow,migration,history}.py tests/test_price_intervals.py
python -m pytest -q tests/test_gx_stop_rehearsal.py --durations=5
VCC_GX_SOAK_CYCLES=30 python -m pytest -q tests/test_gx_stop_rehearsal.py -k soak --durations=5
```

The archive and extended soak runs used Python 3.14.10, HA Core 2026.12.0,
victron-mqtt 2026.11.6, Paho MQTT 2.1.0, Mosquitto 2.0.21 and the Venus OS
3.85 emulator. See [dependency results](compatibility.md) for additional
protocol, trust and stop runs and [transport evidence](evidence.md) for the
readback, SOC, feedback and tariff-loss traces.

## Verify a downloaded release

Run the current rehearsal from the repository root with the same prerequisites.
Set `tag` to the published release under test. Compare the printed commit to the
reviewed release SHA before proceeding. A detached worktree lets the rehearsal
check earlier tags even when its own code has changed.

```bash
tag=v3.0.0-rc.0
git fetch origin "refs/tags/$tag:refs/tags/$tag"
git rev-parse "refs/tags/$tag^{commit}"
```

Once the SHA matches, download the release asset and run the simulation.

```bash
run=$(mktemp -d)
git worktree add --detach "$run/source" "refs/tags/$tag"
gh release download "$tag" --pattern victron_charge_control.zip --dir "$run"
archive="$run/victron_charge_control.zip"
sha256sum "$archive"
python -m dev.gx.rehearse_upgrade --tag "$tag" --archive "$archive" --repository-root "$run/source"
```

Keep the download and its SHA-256 with the run log. Before any HA boot, the
rehearsal checks a private copy against the exact tag and checkout commit,
including all tracked runtime files, the card, license texts and attribution.
It installs those same bytes for the fresh setup and upgrade. For a ZIP check
alone, run `python .github/scripts/package_release.py --verify-only` with the
same three arguments. When finished, run `git worktree remove "$run/source"`.

On both fresh install and completed migration, the rehearsal checks the
diagnostic tag, commit and version. It fetches the card from HA on loopback
using the registered content-hashed URL and checks the response against the
installed bundle. This tests cache invalidation at the URL level. Browser
caches and HACS delivery remain outside the simulation.

## Backup, interruption and rollback

For an actual upgrade, follow the [backup and recovery guide](../../docs/getting-started/migration.md).
Pause mode automations and writers, select Off, check the original GX for
outstanding overrides and record plans, totals and versions. Restart HA
cleanly on v2 and verify Off, paused automations, plans and totals. An
immediate backup after selecting Off can still restore the prior mode.
Save a full pre-upgrade HA backup including history, keep an off-host copy
and retain its key separately. To roll back, restore that backup with matching
v2 dependencies and any external database. Isolate GX write access through
the restored startup. On a real installation, v2 in Off can
still write Idle and feed-in settings. Check GX settings, credentials and
overrides independently before enabling a single writer.

The [archive rehearsal](rehearse_upgrade.py) at `0866745` passed in 59.12 s.
It used a fresh Python process per boot, HA's local backup agent, SecureTar
2026.10.0 and SQLite Recorder.

1. With tagged v2.5.0 Off, advance the import and export counters from
   418/99 to 420/100 kWh at 5 ct/kWh. Edit tomorrow's 10:00 UTC charge slot
   and overlay fixed plan 1 at 11:00 for PV charging. With no-op template
   controls, save Force Charge and confirm it returns on the next boot.
   Select Off, restart HA cleanly on v2, confirm Off, plans, totals and
   history, then call `backup.create`.
2. For each of `v3.0.0-rc.0` and `v3.0.0`, install the ZIP on a clean HA
   configuration and separately upgrade v2 in place. Cancel Repairs at GX
   review, restart, finish with unchanged meters and restart again. In all
   four stages the broker saw reads and zero writes. All 55 original entity
   IDs retained their entry, device and unique IDs during the upgrade.
3. Clear the v3 schedule and advance import to 421 kWh. Verify 3 kWh in
   Recorder. Request a full Core restore with the database, stop HA and
   run its startup restore. Both rollbacks loaded v2.5.0 schema 1.2 Off
   with the original identities, legacy controls, edited and fixed slots,
   2/1 kWh and €0.10/€0.05 cost/revenue. Recorder retained 2 kWh and lost
   the v3-only 3 kWh sample. HA warned of the unfinished SQLite session
   in each live snapshot.

In a separate run with the same no-op controls, we skipped the v2 restart
between selecting Off and creating the backup. The candidate rollback
restored Force Charge even though HA showed Off at backup time.

The separate pytest cases cover entry schemas 1.1 and 1.2, both schedule
Store versions, empty and edited Auto plans, Force confirmation, fixed plan
bases, both daylight-saving transitions, unavailable inputs, independent
meter baselines, interrupted saves, replay and GX replacement.

A local [release workflow](../../.github/workflows/release-drafter.yml)
check also included `v3.0.0-rc.1`. Each 50-file archive carried its exact
tag and checkout SHA, manifest 3.0.0, tracked card, MIT and Apache licenses
and NOTICE. None contained simulator assets. A recording stub received one
upload per simulated triggering tag. This did not test GitHub event dispatch,
credentials or publication.

## Stop and separate resume

The [stop test](../../tests/test_gx_stop_rehearsal.py) compares the subscriber's
trace with Mosquitto ingress. The restart creates a new HA instance in the
same process and configuration directory. Times illustrate one local run.

| Action | HA and broker observations |
| --- | --- |
| Migrate edited Auto with L2 missing | Off, grid unavailable despite a separate meter, permanent 50 W, zero writes. |
| Restore L2, configure charge and resume through Repairs | Grid 300 W. One permanent 0 W write. Its match arrived 0.601 s later. The first RAM request followed the match by 1.5 ms. |
| Charge at a requested 6,500 W with Disable Discharge | RAM bounded to 5,000 W and hold 0 W. Both sent twice, with 5.043 s between RAM writes. |
| Disconnect the observer during the hold and restart HA | Off, previous mode Auto. The latch, permanent check, RAM reset and hold release survived. |
| Trigger an Auto automation before setup and after reconnect with Dynamic ESS enabled | Off throughout. No writes through reconnect and another full refresh interval. |
| Clear Dynamic ESS | Only RAM 0 W and hold −1 on the original `hub4/0`. Both matched. Automation still blocked. |
| Release the stop as an operator, then separately select Auto | Release left Off with zero writes. The new choice requested RAM 5,000 W and hold 0 W. |

## Soak and limits

The 30-cycle soak took **120.86 s** (121.38 s including pytest overhead).
Only the schedule clock advanced by 60 simulated hours. MQTT and watchdog
timing ran in real time. Each cycle exercised Idle to charge, a Mosquitto
process restart, an HA entry reload and a simulated GX override reset during
resumed charge. Every second cycle also waited for automatic reconnect.
All 60 stops and releases completed, with 150 RAM writes and one permanent
Idle write across the run.

Early stop tests disconnected an obsolete observer and omitted HA's restore
state save. The corrected harness selects the current reader and saves state
before shutdown. The archive fixture supplies a frontend URL manager to avoid
a duplicate route in headless v2. It uses no-op HA template numbers and
synthetic SOC, tariff and meter data. This leaves third-party authentication,
Supervisor, apps and encrypted backup recovery untested.

A matching report establishes only the observed setting. It cannot identify
the writer or establish achieved power, physical export limits, override
renewal or expiry, or persistence through a real GX reboot.
