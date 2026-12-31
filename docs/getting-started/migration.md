# Upgrade from v2 and roll back

**v3.0.0 is a candidate.** To stay on stable v2, use the [v2.5.0 guide](https://github.com/johannesWen/Victron-Charge-Controller/blob/v2.5.0/docs/index.md). Upgrading replaces Victron entity mappings with a direct local GX connection. Keep the existing HA entry so your controller, dashboards and history retain their IDs.

## Make a full backup first

1. Check [compatibility](installation.md#check-compatibility). Record your HA and v2 versions, Victron integration and entity mappings, EPEX Spot and other input dependencies. Save the original GX identity, settings, meter readings, controller limits, mode, edited or empty schedule, fixed plans, kWh, cost and revenue totals for comparison.
2. Pause automations that change modes or write ESS settings. Select **Off** in v2. Check the original GX independently for the permanent Idle setting, RAM target, feed-in settings and any discharge limit still in effect. Resolve outstanding overrides with the installer before switching controllers. Keep the v2 dependencies available for rollback.
3. **Restart Home Assistant cleanly while still on v2.** An immediate backup can retain an earlier mode such as Force Charge even when HA shows Off. After restart, verify **Off**, confirm the automations are still paused and compare edited or empty slots, the active fixed plan and totals with your notes. Resolve any discrepancy before continuing.
4. In **Settings → System → Backups → Backup now → Manual backup**, create a **full pre-upgrade HA backup** including Home Assistant settings, history (Recorder) and all available apps and folders. Back up any external database and separately managed services too. See [HA backup and restore](https://www.home-assistant.io/common-tasks/general/backups/).
5. Confirm completion and date under **Show all backups**. Keep a protected copy off the HA host and store its matching [encryption key](https://www.home-assistant.io/more-info/backup-emergency-kit/) separately. Retain this backup through candidate testing. A later v3 backup cannot replace it.

## Connect the existing entry

1. [Install the candidate](installation.md#install-the-candidate) in place of the old component files, keeping the HA configuration and stored data. **Do not remove and re-add the entry.**
2. Open **Settings → System → Repairs → Connect this controller to your local GX**. Review the saved mode and old override, then complete the [five setup steps](setup.md). Migration holds control Off and blocks ESS writes, including attempts from automations.
3. Check the service IDs in step 2. A single Settings or RAM override instance such as `0` needs no selection. Open **Technical details and GX readings** to compare alternatives. Check every prefilled input. Keep independent HA meters. Replace old Victron grid mirrors with the corresponding GX source and clear mirrored energy fields to use the selected GX meter. Confirm **I checked which counters to keep** when prompted.
4. If interrupted, reopen Repairs after restart. Finish any open setup wizard first. Unsaved fields may need re-entry. If a saved plan or control record cannot be read, stay Off, check storage and reload the integration. Preserve the backup and avoid editing or deleting HA storage.

### Review a previous discharge override

If Repairs shows an old `number.*` entity, return to **Review the previous discharge override** after setup. An entity ID alone cannot establish target or ownership.

- If you verified and independently resolved the original hold, select only the first option.
- Otherwise, confirm all three remaining checks only if the old entity belonged to this GX, addressed this exact `hub4/<instance>/Overrides/MaxDischargePower` RAM override and the controller still owes a release. The hold must still read `0 W`. The controller tracks release on that target after migration, subject to safety checks.

If unsure, cancel. A persistent discharge setting or another GX requires separate review on the original system. Never send a blind release.

## Check what was restored

After setup, [verify readings](verify.md) while **Off**. Compare controller device and entity IDs, limits, tariffs, counters and history with your notes. Earlier fixed History rates become [formulas](../operating-guides/epex-price-formulas.md) where no formula existed. Check blocked hours, edited or empty intervals and the active fixed plan in **Plan**. Compare UTC offsets for repeated daylight-saving hours.

Unchanged counters retain their baselines. Each changed direction starts from its first valid reading without adding a jump. Switching import from 420 to 9,000 kWh adds zero. A subsequent 9,001 kWh adds 1 kWh. Export history is independent.

If the saved mode was Off, there is no previous mode to resume. After migration, select the first active mode directly in HA. Automations cannot start it for you. If HA restored an active v2 mode, review **Resume previous mode or keep control Off** in Repairs or the one-time offer in Overview.

- **Resume previous Auto** keeps edits, fixed overlays and an intentionally empty plan until a replan, recalculation or tariff change. Selecting **Auto** normally rebuilds the schedule.
- Resuming Force Charge or Force Discharge requires confirmation and can start immediately outside the plan.
- Submit the Repair with resume unchecked to stay Off and dismiss the offer. Choosing an active mode also ends the offer.

## Roll back to v2

!!! warning "Restore the matching backup"
    Installing an older ZIP alone cannot reverse migrated data. A full restore also rolls back unrelated HA changes and history made since that backup.

1. Pause automations and select **Off**. Check [pending cleanup](../troubleshooting.md#controller-switched-to-off-or-stopped-updating). If offline, assume overrides may remain. Keep competing writers disabled. Record any unresolved work before replacing v3 data.
2. In **Settings → System → Backups → Show all backups**, select or upload the matching **pre-upgrade** backup made after verifying Off on the v2 restart. Restore all parts, including HA settings and history. Supply the matching encryption key if required. Restore external databases and services to the same point. If HA cannot start, follow the [onboarding restore procedure](https://www.home-assistant.io/common-tasks/general/backups/#restoring-a-backup-during-onboarding).
3. Confirm the restored versions and dependencies, including the v2 Victron integration, separate permanent and RAM controls, price sources and meters. Confirm automations remain paused. Check **Off**, entity IDs, edited slots, fixed plan, tariff formulas and import/export kWh, cost and revenue against the backup. Check [v2 setup](https://github.com/johannesWen/Victron-Charge-Controller/blob/v2.5.0/docs/getting-started/setup.md) and [verification](https://github.com/johannesWen/Victron-Charge-Controller/blob/v2.5.0/docs/getting-started/verify.md).
4. **HA cannot restore GX settings, credentials or outstanding overrides.** Independently verify the original installation, MQTT access, tokens, permanent and RAM setpoints, discharge hold and feed-in restrictions. Revoke unused candidate access on the GX. Resolve discrepancies before enabling a single v2 writer.

## Replace a GX

A different installation requires **Reconfigure → Replace the current GX**. Start Off, resolve overrides on the old installation and verify the replacement with its own credentials and certificates. Confirm resolution only after checking the original target, even if it is offline. Recheck service instances, limits, guards, meters and baselines. Settings and plans stay with the entry. Commands and cleanup never transfer. The replacement starts Off and requires deliberate activation.
