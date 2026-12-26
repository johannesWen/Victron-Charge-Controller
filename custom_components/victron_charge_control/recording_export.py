"""Generate shareable evidence in a worker. Never consult current controller state."""

from collections import Counter
import csv
from datetime import datetime, timedelta
from html import escape
from io import TextIOWrapper
import math
import shutil
import struct
from tempfile import TemporaryFile
from zipfile import ZIP_DEFLATED, ZipFile
from zoneinfo import ZoneInfo

import orjson

from .export_fields import READINGS, READING, environment, evidence
from .recording_analysis import Findings
from .recording_store import INTERVALS, RESERVE, decode


def _iso(stamp):
    return stamp.isoformat(timespec="microseconds")


def _context(row):
    """Include effective settings without disclosing a previous change."""
    item = evidence(row)
    if item["kind"] == "settings":
        item["data"].pop("changes", None)
    return item


class Archive:
    """Bound memory to short block reads, effective state and a capped report."""

    def __init__(self, store, session, options):
        self.store = store
        self.session = session
        self.options = options
        self.origin = datetime.fromisoformat(session["started_at"])
        finish = self.origin + timedelta(seconds=session["duration_seconds"])
        self.end = min(finish, options.get("end", finish))
        self.requested_start = max(self.origin, options.get("start", self.origin))
        self.context = min(options["context_seconds"], (self.requested_start - self.origin).total_seconds())
        self.start = self.requested_start - timedelta(seconds=self.context)
        self.full = self.start == self.origin and self.end == finish
        self.counts = Counter()
        self.quality = Counter()
        self.timeline = []
        self.analysis = Findings()
        self.last_decision = None
        self.settings = self.status = self.watchdog = None
        self.baseline = {}
        self.readings = {}
        self.before = {}
        self.context_rows = {}
        self.first = session["total_rows"]
        self.roles = set()
        self.missing = set()
        self.drops = Counter()
        self.unknown_loss = False
        self.file = None

    def rows(self, kind=None, offset=0, through=None):
        sequence = offset
        for last, payload in self.store.payloads(self.session, offset):
            for row in decode(payload):
                if offset and row["sequence"] < offset:
                    continue
                if through is not None and sequence > through:
                    return
                if row["sequence"] != sequence:
                    raise ValueError
                sequence += 1
                if kind == "event":
                    if row["kind"] in ("sample", "decision", "command"):
                        continue
                elif kind and kind != row["kind"]:
                    continue
                if row["kind"] == "gap" and not self.full:
                    if gap := self.clip_gap(evidence(row)):
                        yield gap
                    continue
                stamp = datetime.fromisoformat(row["timestamp"])
                if row.get("context") or (not self.full and stamp < self.start):
                    if kind is None:
                        self.remember(_context(row))
                    elif row.get("context") and self.start == self.origin:
                        yield _context(row)
                    continue
                if not self.full and stamp > self.end:
                    continue
                item = evidence(row)
                if self.options["include_notes"] and item["kind"] == "marker" and isinstance(row.get("private_note"), str):
                    item["private_note"] = row["private_note"][:500]
                yield item
            if sequence != last + 1:
                raise ValueError
            if self.file and self.file.tell() > self.next_check:
                self.check_space()

    def clip_gap(self, row):
        """The gap row may be flushed well after the missed observations."""
        data = row["data"]
        start, end = data["from_seconds"], data["to_seconds"]
        # UTC bounds are inclusive and have microsecond precision. A ring
        # prefix can otherwise place the last missed sample just past the gap.
        low = max(round(start, 6), (self.start - self.origin).total_seconds())
        high = min(round(end, 6), (self.end - self.origin).total_seconds())
        if high < low:
            return None
        if data["dropped_samples"]:
            history = self.session.get("history_seconds", 0)
            interval = 1 if start < history else INTERVALS[self.session["profile"]]
            first = start
            if data.get("reason") == "restart":
                # Live sampling starts at the end of the prepended ring history.
                first = history + (math.floor((start - history) / interval) + 1) * interval
            skipped = max(0, math.ceil(round(low - first, 6) / interval))
            through = min(data["dropped_samples"], math.floor(round(high - first, 6) / interval) + 1)
            data["dropped_samples"] = max(0, through - skipped)
        if data["dropped_events"] and (low > round(start, 6) or high < round(end, 6)):
            data.update(unknown_loss=True, dropped_events=0)
        data.update(from_seconds=low, to_seconds=high)
        stamp = self.origin + timedelta(seconds=high)
        row.update(timestamp=_iso(stamp), elapsed_seconds=high)
        if zone := self.session.get("environment", {}).get("time_zone"):
            row["local_offset"] = stamp.astimezone(ZoneInfo(zone)).isoformat()[-6:]
        return row

    def linked_evidence(self, row):
        """Apply the same context filter to links resolved by a direct seek."""
        if row.get("context") or datetime.fromisoformat(row["timestamp"]) < self.start:
            return _context(row) | {"context": True}
        return evidence(row)

    def remember(self, row):
        """Fold prior changes into a baseline. Never copy an earlier marker or change log."""
        kind, data = row["kind"], row["data"]
        if kind in ("baseline", "sample", "change"):
            self.baseline.update(data)
            self.analysis.grid_source(data)
            self.readings.update(data)
        elif kind == "safety":
            self.status = data
        elif kind == "settings":
            self.before[kind] = row
            self.settings = data
        elif kind == "decision":
            self.before[kind] = row
        elif kind == "command" and data["command_id"] and data["transition"] != "suppressed":
            if data["transition"] == "sent":
                self.before["sent", data["role"]] = row
            self.before["command", data["role"]] = row

    def link(self, row):
        if row and self.start > self.origin:
            self.context_rows[row["sequence"]] = row | {"context": True}

    def prior_reference(self, ref):
        if ref and (match := self.store.reference(self.session, ref, self.first)):
            self.link(_context(match))
            return True
        return False

    def check_space(self):
        if shutil.disk_usage(self.store.path.parent).free < RESERVE + 8_000_000:
            raise OverflowError
        self.next_check = self.file.tell() + 4_000_000

    def observe(self, row):
        kind, data = row["kind"], row["data"]
        self.analysis.observe(row)
        self.first = min(row["sequence"], self.first)
        self.counts[kind] += 1
        if kind in ("baseline", "sample", "change"):
            self.readings.update(data)
            if kind == "sample":
                self.quality.update(item["state"] for item in data.values())
            if kind == "baseline" and not self.baseline and self.start == self.origin:
                self.baseline = data
            return
        detail = ""
        if kind == "settings":
            if not self.settings and self.start == self.origin:
                self.settings = data
            detail = f'{data["origin"]} · {data["revision"]} · {data["values"].get("control_mode")}'
        if kind == "safety":
            self.status = data
            detail = data.get("reason") or data.get("blocker") or data["mode"]
            if data["latched"]:
                self.watchdog = row
        if kind == "command":
            if data["role"] not in self.roles:
                self.roles.add(data["role"])
                if self.start > self.origin:
                    self.prior_reference(data.get("decision_id"))
            for phase in ("sent", "command"):
                previous = self.before.get((phase, data["role"]))
                if previous and previous["data"]["command_id"] == data["command_id"]:
                    self.link(previous)
            if data["transition"] not in ("failed", "timeout", "mismatch") and (
                data["transition"] not in ("sent", "confirmed") or data["refresh"]
            ):
                return
            unit = "" if data["role"] == "dc_pv" else " W"
            detail = f'{data["role"]} {data["transition"]} · effective {data["effective"]}{unit}'
        if kind == "decision":
            reasons = ", ".join(data["reasons"])
            detail = f'{data["desired_action"]} · target {data["target_setpoint_w"]} W'
            if reasons:
                detail += f" · {reasons}"
            if detail == self.last_decision:
                return
            self.last_decision = detail
        if kind == "incident":
            detail = f'{data["fault"]} · {data["phase"]} · rules v{data["version"]}'
        if kind == "gap":
            self.drops.update({key: data[key] for key in ("dropped_events", "dropped_samples")})
            self.unknown_loss |= data["unknown_loss"]
            detail = data.get("reason", "missing observations")
        line = f'- {row["timestamp"]} #{row["sequence"]} {kind} {detail}'
        if len(self.timeline) < 200:
            if "private_note" in row:
                note = escape(row["private_note"]).replace("`", "&#96;")
                line += " · `" + " ".join(note.splitlines()) + "`"
            self.timeline.append(line)

    def metadata(self):
        session = self.session
        coverage = {
            "samples": self.counts["sample"], "dropped_samples": self.drops["dropped_samples"],
            "dropped_events": self.drops["dropped_events"], "unknown_loss": self.unknown_loss,
        }
        if self.full:
            coverage.update({key: session[key] for key in coverage})
        coverage["expected_samples"] = coverage["samples"] + coverage["dropped_samples"]
        coverage["completeness"] = (
            coverage["samples"] / coverage["expected_samples"] if coverage["expected_samples"] else None
        )
        # A merged ring prefix is always High Detail. Cooldown markers after
        # sampling stopped do not create an expectation of missing readings.
        low = (self.start - self.origin).total_seconds()
        high = (self.end - self.origin).total_seconds()
        history = max(0, min(high, session.get("history_seconds", 0)) - low)
        sampling = max(0, min(high, session.get("sampling_seconds", high)) - low)
        return {
            "history_seconds": history, "history_interval_seconds": 1 if history else None,
            "sampling_seconds": sampling,
            **environment(session.get("environment", {})), "format_version": 1, "recording_format": session.get("recording_format", 0),
            "variant": self.options["variant"], "include_notes": self.options["include_notes"],
            "start": _iso(self.start), "end": _iso(self.end), "profile": session["profile"],
            "context_seconds": self.context, "context_truncated": self.context < self.options["context_seconds"],
            "missing_context": sorted(self.missing), "interval_seconds": INTERVALS[session["profile"]],
            "units": {"power": "W", "energy": "kWh", "soc": "%", "prices": "1 EUR/kWh = 100 ct/kWh"},
            "signs": {"grid": "positive import", "battery": "positive charging",
                      "feed_in": "0 prevents export, -1 unlimited"},
            "counts": self.counts, "coverage": coverage, "quality": self.quality,
            "severity": self.analysis.severity, "analysis_version": self.analysis.version,
        }

    def report(self, meta):
        values = (self.settings or {}).get("values", {})
        coverage = meta["coverage"]
        build = meta["build"]
        release = " · ".join(f"{key} {value}" for key, value in build.items()) or "unavailable"
        libraries = " · ".join(f"{key} {value}" for key, value in meta["libraries"].items()) or "unavailable"
        return "\n".join([
            "# Victron Charge Control incident report",
            f'{meta["variant"].title()} · {meta["start"]} to {meta["end"]} · {meta.get("time_zone", "Unknown")}',
            "", "## Environment",
            f'- GX {meta["model"]} {meta["firmware"] or ""}',
            f'- Home Assistant {meta["home_assistant"] or "unavailable"}',
            f"- Integration {release}", f"- Libraries {libraries}",
            "", "## Initial settings",
            f'- Mode {values.get("control_mode")} · SOC {values.get("min_soc")}–{values.get("max_soc")}% '
            f'· hysteresis {values.get("soc_hysteresis")}%',
            f'- Grid limits {values.get("min_grid_setpoint")} to {values.get("max_grid_setpoint")} W',
            f'- Charge allowed {values.get("charge_allowed")} · Discharge allowed {values.get("discharge_allowed")}',
            "", "## Coverage",
            f'- Missing context · {", ".join(meta["missing_context"]) or "none"}',
            f'- Profile {meta["profile"]} · {coverage["samples"]}/{coverage["expected_samples"]} samples',
            f'- Dropped samples {coverage["dropped_samples"]} · Dropped events {coverage["dropped_events"]} '
            f'· Unknown loss {coverage["unknown_loss"]}',
            "- " + " · ".join(f"{key} {count}" for key, count in self.counts.items()),
            "", "## Findings (first 50)",
            f'Critical {meta["severity"]["critical"]} · Warnings {meta["severity"]["warning"]} '
            f'· Observations {meta["severity"]["observation"]}',
            "", f'Analysis rules v{meta["analysis_version"]}. Findings are investigation leads only. '
            "Measured power alone cannot establish a fault or identify a writer.", "",
            *(f'- {item["timestamp"]} #{item["sequence"]} {item["severity"]} · {item["rule"]} v{item["version"]}'
              f' · {item["threshold"]} · {item["evidence"]}' for item in self.analysis.findings),
            "", "## Timeline (first 200 relevant events)", *self.timeline, "",
        ])

    def measurements(self, archive):
        fields = ("sequence", "timestamp", "local_offset", "elapsed_seconds")
        with archive.open("measurements.csv", "w") as stream, TextIOWrapper(stream, encoding="utf-8", newline="") as text:
            writer = csv.writer(text)
            writer.writerow([*fields, *(
                key if col == "value" else f"{key}_{col}" for key in READINGS for col in READING
            )])
            for row in self.rows("sample"):
                data = row["data"]
                writer.writerow([*(row[k] for k in fields), *(
                    data.get(key, {}).get(col) for key in READINGS for col in READING
                )])

    def original(self, archive):
        """Lossless envelope for a single unknown recording, never the entire HA database."""
        archive.writestr("summary.json", self.store.original_summary(self.session))
        with archive.open("evidence.bin", "w") as stream:
            for last, payload in self.store.payloads(self.session):
                stream.write(struct.pack(">QQ", last, len(payload)))
                stream.write(payload)
                if self.file.tell() > self.next_check:
                    self.check_space()

    def build(self):
        if self.options["action"] == "original":
            return self.download(None)
        for row in self.rows():
            self.observe(row)
        for key in ("settings", "decision"):
            self.link(self.before.get(key))
        for prior in tuple(self.context_rows.values()):
            if prior["kind"] == "decision":
                ref = prior["data"].get("revision")
                if not self.settings or ref != self.settings.get("revision"):
                    if not self.prior_reference(ref):
                        self.missing.add("linked settings")
        if not self.baseline:
            self.missing.add("baseline")
        if not self.settings:
            self.missing.add("settings")
        if not self.before.get("decision"):
            self.missing.add("preceding decision")
        meta = self.metadata()
        if self.options["action"] == "preview":
            return meta
        if self.options["action"] == "report":
            return {"report": self.report(meta)}
        return self.download(meta)

    def download(self, meta):
        """One anonymous file. Separate scans avoid an uncompressed copy of each series."""
        self.file = TemporaryFile(dir=self.store.path.parent)
        try:
            self.check_space()
            with ZipFile(self.file, "w", ZIP_DEFLATED, compresslevel=3) as archive:
                if meta is None:
                    self.original(archive)
                else:
                    self.filtered(archive, meta)
            self.check_space()
            self.file.seek(0)
            return self.file
        except BaseException:
            self.file.close()
            raise

    def filtered(self, archive, meta):
        self.measurements(archive)
        for kind in ("decision", "command", "event"):
            with archive.open(f"{kind}s.jsonl", "w") as stream:
                for _, row in sorted(self.context_rows.items()):
                    if kind == row["kind"] or kind == "event" and row["kind"] == "settings":
                        stream.write(orjson.dumps(row, option=orjson.OPT_APPEND_NEWLINE))
                for row in self.rows(kind):
                    stream.write(orjson.dumps(row, option=orjson.OPT_APPEND_NEWLINE))
        archive.writestr("metadata.json", orjson.dumps(meta))
        archive.writestr("configuration.json", orjson.dumps({
            "baseline": self.baseline, "settings": self.settings,
        }))
        archive.writestr("diagnostics.json", orjson.dumps({
            "status": self.status, "last_watchdog": self.watchdog, "counters": self.counts,
            "capabilities": {key: value["state"] for key, value in self.readings.items()},
        }))
        archive.writestr("report.md", self.report(meta))
