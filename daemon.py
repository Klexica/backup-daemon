"""
daemon.py — BackupDaemon entry point

Two modes, both invoked by Windows Task Scheduler (no long-running process):

  --shutdown   Called at PC shutdown.
               For each job: if files changed -> snapshot.
               If share unreachable -> queue job for next startup.
               Monthly forced backup (1st of month) snapshots all jobs regardless.

  --startup    Called at PC startup/login.
               Drains the queue: backs up any jobs that were queued
               because the share was unreachable at last shutdown.

Usage:
    python daemon.py --shutdown
    python daemon.py --startup
    python daemon.py --shutdown --config path/to/config.toml
"""

import argparse
import logging
import sys
import tomllib
from datetime import date
from pathlib import Path

import change_detect
import queue
from notify import notify_failure
from snapshot import take_snapshot


# ------------------------------------------------------------------ #
#  Logging
# ------------------------------------------------------------------ #

def _setup_logging(log_path: str | None) -> None:
    handlers: list[logging.Handler] = [logging.StreamHandler(sys.stdout)]
    if log_path:
        try:
            Path(log_path).parent.mkdir(parents=True, exist_ok=True)
            handlers.append(logging.FileHandler(log_path, encoding="utf-8"))
        except OSError as e:
            print(f"WARNING: Could not open log file {log_path!r}: {e}", file=sys.stderr)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s  %(levelname)-8s  %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        handlers=handlers,
    )


# ------------------------------------------------------------------ #
#  Config
# ------------------------------------------------------------------ #

def _load_config(config_path: Path) -> dict:
    if not config_path.exists():
        sys.exit(f"Config file not found: {config_path}")
    with open(config_path, "rb") as f:
        config = tomllib.load(f)
    for key in ("samba_root", "state_dir", "jobs"):
        if key not in config:
            sys.exit(f"Config missing required key: '{key}'")
    for job in config["jobs"]:
        for field in ("name", "source", "files"):
            if field not in job:
                sys.exit(f"Job '{job.get('name', '?')}' missing required field: '{field}'")
        job.setdefault("detect", "mtime")
    config.setdefault("monthly_forced", True)
    return config


def _share_reachable(samba_root: str) -> bool:
    try:
        return Path(samba_root).exists()
    except OSError:
        return False


# ------------------------------------------------------------------ #
#  Shutdown handler
# ------------------------------------------------------------------ #

def run_shutdown(config: dict, logger: logging.Logger) -> None:
    samba_root = config["samba_root"]
    state_dir  = Path(config["state_dir"])
    jobs       = config["jobs"]
    reachable  = _share_reachable(samba_root)
    today      = date.today()
    force_all  = config["monthly_forced"] and today.day == 1

    if force_all:
        logger.info("Monthly forced backup — snapshotting all jobs regardless of changes")

    if not reachable:
        logger.warning("Samba share not reachable: %s", samba_root)
        notify_failure(
            "BackupDaemon — Share Unreachable",
            f"Could not reach {samba_root}. Affected jobs queued for next startup.",
        )

    for job in jobs:
        name = job["name"]

        changed = change_detect.has_changed(job, state_dir)
        needs_backup = force_all or changed
        if not needs_backup:
            continue

        # Monthly snapshots get a label so you can tell at a glance
        # whether that month's backup actually had new content
        label = None
        if force_all:
            label = "C" if changed else "U"

        if not reachable:
            queue.add(state_dir, name)
            logger.info("[%s] Queued — share unavailable", name)
            continue

        result = take_snapshot(job, samba_root, label=label)
        if result:
            change_detect.save_state(job, state_dir)
            queue.remove(state_dir, name)
        else:
            queue.add(state_dir, name)
            notify_failure(
                f"BackupDaemon — Snapshot Failed",
                f"Job '{name}' failed to back up. Queued for next startup. Check the log.",
            )

    logger.info("Shutdown backup pass complete.")


# ------------------------------------------------------------------ #
#  Startup handler
# ------------------------------------------------------------------ #

def run_startup(config: dict, logger: logging.Logger) -> None:
    samba_root = config["samba_root"]
    state_dir  = Path(config["state_dir"])
    pending    = queue.load(state_dir)

    if not pending:
        logger.info("No queued jobs — nothing to do at startup.")
        return

    logger.info("Queued jobs to process: %s", ", ".join(pending))

    if not _share_reachable(samba_root):
        logger.warning(
            "Share still unreachable at startup — queue preserved: %s", samba_root
        )
        notify_failure(
            "BackupDaemon — Share Still Unreachable",
            f"Queued jobs could not run: {', '.join(pending)}. Will retry next startup.",
        )
        return

    job_map = {j["name"]: j for j in config["jobs"]}

    for name in pending:
        job = job_map.get(name)
        if job is None:
            logger.warning("Queued job '%s' not in config — removing", name)
            queue.remove(state_dir, name)
            continue

        result = take_snapshot(job, samba_root)
        if result:
            change_detect.save_state(job, state_dir)
            queue.remove(state_dir, name)
            logger.info("[%s] Startup queue backup complete", name)
        else:
            notify_failure(
                "BackupDaemon — Startup Backup Failed",
                f"Job '{name}' failed again at startup. Check the log.",
            )
            logger.warning("[%s] Startup backup failed — stays in queue", name)

    logger.info("Startup queue drain complete.")


# ------------------------------------------------------------------ #
#  Entry point
# ------------------------------------------------------------------ #

def main() -> None:
    parser = argparse.ArgumentParser(description="BackupDaemon")
    parser.add_argument(
        "--config",
        default=str(Path(__file__).parent / "config.toml"),
    )
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--shutdown", action="store_true")
    mode.add_argument("--startup",  action="store_true")
    args = parser.parse_args()

    config = _load_config(Path(args.config))
    _setup_logging(config.get("log_file"))
    logger = logging.getLogger(__name__)

    if args.shutdown:
        run_shutdown(config, logger)
    elif args.startup:
        run_startup(config, logger)


if __name__ == "__main__":
    main()