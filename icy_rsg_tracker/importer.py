"""Adding SpeedRunIGT records to each instance's runs.csv.

Every instance writes to the same records folder, so each record is matched to an
instance by world name (see config.Instance). Records matching no instance are ignored.

A record is (re)read if it is new, or if it changed after that instance's runs.csv was
last written. That covers a world that was still being played at the last import: its
row is replaced with the newer data. (latest_world.json can't be used to tell which
world is in progress: with SeedQueue it isn't updated when you play worlds from the wall.)
"""

import json
import os
import shutil
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

from . import deaths, hermes, phases, runs_csv, stats
from .records import load_record, read_record_json

# Why a record isn't tracked
OTHER_INSTANCE = "from other instances"
SET_SEED = "set seed"
CHEATS_AT_START = "cheats on from world creation"
NOT_SURVIVAL = "not created as a survival world"

# Hermes writes a world's play log as the world closes, which can be just after SpeedRunIGT
# writes the record: runs this recent without one have their play log looked for again.
PLAY_LOG_RECHECK = timedelta(seconds=60)
# What runs.csv keeps from a play log, so it isn't lost when the world is deleted.
PLAY_LOG_COLUMNS = ("seed", *hermes.ITEMS, *hermes.DETAILS, *phases.COLUMNS, "phases", "play_log_key")


@dataclass
class InstanceResult:
    added: int = 0
    updated: int = 0
    total: int = 0
    changed_ids: list = field(default_factory=list)  # run_ids added or updated
    kept_without_record: int = 0  # a rebuild's runs whose record is gone, kept as they were
    rows: list = field(default_factory=list, repr=False)  # all rows, sorted by date


@dataclass
class ImportResult:
    instances: dict = field(default_factory=dict)  # instance name -> InstanceResult
    ignored: dict = field(default_factory=dict)    # reason -> count of records
    unreadable: list = field(default_factory=list)
    # Runs that just ended whose play log hasn't turned up yet: the watcher keeps importing
    # (every few seconds, for up to PLAY_LOG_RECHECK) until it does.
    awaiting_play_log: int = 0


class _InstanceState:
    def __init__(self, path, rebuild):
        self.path = path
        if rebuild and path.exists():
            shutil.copy2(path, path.with_suffix(".csv.bak"))
        existing = runs_csv.load_rows(path)
        # What came from play logs before, kept in a rebuild for worlds deleted since.
        self.previous = {row["run_id"]: row for row in existing}
        self.by_id = {} if rebuild else dict(self.previous)
        self.last_written = path.stat().st_mtime if (path.exists() and not rebuild) else 0
        self.result = InstanceResult()
        self.world_deaths = None  # {world name: WorldDeaths} from the game logs, read lazily


def import_records(cfg, rebuild=False, ignored=None, write_unchanged=True, progress=None):
    """Import new/changed records for every instance.

    ignored: optional dict {run_id: (mtime, reason)} kept between calls (by the watcher)
        so records that aren't tracked aren't re-read until they change.
    write_unchanged: rewrite files for instances with no changed runs too (keeps the
        date-based stats windows like last_7_days current).
    """
    states = {inst.name: _InstanceState(cfg.runs_csv(inst), rebuild) for inst in cfg.instances}
    ignored = {} if (ignored is None or rebuild) else ignored
    result = ImportResult()

    with os.scandir(cfg.records_dir) as entries:
        records = [(e.name[:-5], e.stat().st_mtime, Path(e.path))
                   for e in entries if e.name.endswith(".json")]

    worlds = {}  # instance name -> the worlds in its saves folder (hermes.saved_worlds)
    for done, (run_id, mtime, record_path) in enumerate(records):
        if progress and done % 25 == 0:  # progress(records done, records in all), for a rebuild's counter
            progress(done, len(records))
        # Skip records already handled and unchanged since, without opening them.
        if run_id in ignored and ignored[run_id][0] == mtime:
            continue
        owner = next((s for s in states.values() if run_id in s.by_id), None)
        if owner and mtime <= owner.last_written:
            continue
        try:
            run = load_record(record_path)
        except (OSError, ValueError, KeyError) as e:
            # Most likely SpeedRunIGT is writing the file right now; it gets picked up next time.
            result.unreadable.append(f"{record_path.name}: {e}")
            continue

        instance = cfg.instance_for(run.world_name)
        reason = None
        if instance is None:
            reason = OTHER_INSTANCE
        elif run.run_type != "random_seed" and not cfg.include_set_seed:
            reason = SET_SEED
        elif run.cheats_at_start:
            reason = CHEATS_AT_START
        elif not run.survival:
            reason = NOT_SURVIVAL
        if reason:
            ignored[run_id] = (mtime, reason)
            if owner:
                owner.by_id.pop(run_id)  # tracked before, but not any more
                owner.result.changed_ids.append(run_id)
            continue

        ignored.pop(run_id, None)
        state = states[instance.name]
        if run_id in state.by_id:
            state.result.updated += 1
        else:
            state.result.added += 1
        state.result.changed_ids.append(run_id)
        death_counts = death_times = death_resets = None
        if run.deaths:
            if state.world_deaths is None:  # read the logs once per import, only if needed
                state.world_deaths = deaths.scan_logs(
                    instance.logs_dir, cfg.instance_dir(instance) / "log_cache.json")
            world = state.world_deaths.get(run.world_name)
            death_counts = deaths.death_columns(run.deaths, world, run.cheats_from_rta is not None)
            try:
                death_times = deaths.death_times(world, read_record_json(record_path))
            except (OSError, ValueError):
                death_times = None
            if death_times is not None:  # the log's deaths match the record's, one for one
                death_resets = [d.respawn for d in world.deaths]
        old = state.previous.get(run_id)
        world_in_logs = bool(run.deaths) and state.world_deaths.get(run.world_name) is not None
        if instance.name not in worlds:
            worlds[instance.name] = hermes.saved_worlds(instance.minecraft_dir)
        key = hermes.play_log_key(instance.minecraft_dir, run.world_name, worlds[instance.name])
        if key and old and old["play_log_key"] == key:
            # The same play log as last time, read by the same version: keep what came from it
            # without opening it (this is most of a rebuild's time).
            row = runs_csv.run_to_row(run, death_counts, death_times, death_resets)
            row.update({c: old[c] for c in PLAY_LOG_COLUMNS})
        else:
            play_log = hermes.read_play_log(instance.minecraft_dir, run.world_name, run.completed) if key else None
            row = runs_csv.run_to_row(run, death_counts, death_times, death_resets, play_log)
            if play_log:
                row["play_log_key"] = key or ""
            elif old and _has_play_log(old):  # the world is gone now
                row.update({c: old[c] for c in PLAY_LOG_COLUMNS})
            if play_log and old and _has_play_log(old):
                _keep_lost_play_log_columns(row, old, play_log["phases"])
        if old and run.deaths and not world_in_logs:
            _keep_lost_death_columns(row, old)
        state.by_id[run_id] = row

    if progress:
        progress(len(records), len(records))

    if rebuild:
        # A run whose record has been deleted since is kept as it was (a record that's there but
        # not tracked any more is in `ignored`; one that couldn't be read is kept too).
        for state in states.values():
            for run_id, row in state.previous.items():
                if run_id not in state.by_id and run_id not in ignored:
                    state.by_id[run_id] = row
                    state.result.kept_without_record += 1

    for instance in cfg.instances:
        result.awaiting_play_log += _recheck_play_logs(instance, states[instance.name])

    for name, state in states.items():
        rows = list(state.by_id.values())
        runs_csv.compute_derived(rows, cfg.session_gap_minutes)
        if write_unchanged or state.result.changed_ids or rebuild:
            runs_csv.save_rows(state.path, rows)
            stats.write_stats(state.path.parent, rows, cfg.session_gap_minutes)
        state.result.total = len(rows)
        state.result.rows = rows
        result.instances[name] = state.result

    for _, reason in ignored.values():
        result.ignored[reason] = result.ignored.get(reason, 0) + 1
    return result


def _keep_lost_play_log_columns(row, old, phases_summary):
    """When a play log is read again but a file its old values came from is gone (the ghost, or
    the saved chunks; a reset run doesn't read the chunks), keep those old values instead of
    blanking them."""
    try:
        had_ghost = bool(json.loads(old.get("phases") or "{}").get("distances"))
    except ValueError:
        had_ghost = False
    if had_ghost and not phases_summary.get("distances"):
        # No ghost now: no positions, so no distances, terrain, bastion or buried treasures.
        for c in phases.GHOST_COLUMNS:
            if old.get(c) and not row.get(c):
                row[c] = old[c]
        if old.get("last_structure") == "buried_treasure" and row.get("last_structure") != "buried_treasure":
            for c in ("last_structure", "bucket_1", "bucket_2"):  # found from the ghost and the chunks
                row[c] = old[c]
        row["phases"] = old["phases"]  # its distances and structures came from the ghost
    elif not phases_summary.get("chunks"):
        for c in phases.CHUNK_COLUMNS:
            if old.get(c) and not row.get(c):
                row[c] = old[c]


def _keep_lost_death_columns(row, old):
    """When the game logs no longer have the world (deleted or rotated away), keep the death
    split and times worked out from them before, if the record's death count is the same."""
    if old.get("deaths") != row["deaths"]:
        return
    for c in ("deaths_with_respawn", "deaths_without_respawn", "death_times"):
        if old.get(c) and not row.get(c):
            row[c] = old[c]


def _has_play_log(row):
    return row["beds"] != ""  # every play log gives the item counts, even if they're 0


def _recheck_play_logs(instance, state, now=None):
    """Fill in what comes from the play log for runs that ended in the last PLAY_LOG_RECHECK,
    if their play log has appeared since they were imported. Returns how many of those runs
    still have none."""
    if not instance.minecraft_dir:
        return 0
    since = runs_csv.format_date((now or datetime.now()) - PLAY_LOG_RECHECK)
    waiting = 0
    for run_id, row in state.by_id.items():
        if _has_play_log(row) or row["date"] < since:
            continue
        if log := hermes.read_play_log(instance.minecraft_dir, row["world_name"], row["result"] == "finished"):
            row.update(runs_csv.play_log_columns(log))
            row["play_log_key"] = hermes.play_log_key(instance.minecraft_dir, row["world_name"]) or ""
            state.result.updated += 1
            state.result.changed_ids.append(run_id)
        else:
            waiting += 1
    return waiting
