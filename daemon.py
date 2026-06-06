"""
daemon.py — BackupDaemon backup logic

Contains run_shutdown(), run_startup(), and run_monthly() which are called
by service.py (the Windows Service) or Task Scheduler for normal operation.

Can also be invoked directly for testing without installing the service:

  --shutdown   Runs the shutdown backup pass and exits.
  --startup    Drains the queue and exits.
  --monthly    Forces a snapshot of all jobs regardless of changes and exits.

Usage:
    python daemon.py --shutdown
    python daemon.py --startup
    python daemon.py --monthly
    python daemon.py --shutdown --config path/to/config.toml
"""

import argparse
import logging
import sys
import tomllib
import os
import subprocess
from datetime import date
from pathlib import Path

import change_detect
import job_queue as queue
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
        job.setdefault("monthly_only", False)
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

    if not reachable:
        logger.warning("Samba share not reachable: %s", samba_root)
        notify_failure(
            "BackupDaemon — Share Unreachable",
            f"Could not reach {samba_root}. Affected jobs queued for next startup.",
        )

    for job in jobs:
        if job.get("monthly_only", False):
            continue

        name = job["name"]

        changed = change_detect.has_changed(job, state_dir)
        if not changed:
            continue

        if not reachable:
            queue.add(state_dir, name)
            logger.info("[%s] Queued — share unavailable", name)
            continue

        result = take_snapshot(job, samba_root)
        if result:
            change_detect.save_state(job, state_dir)
            queue.remove(state_dir, name)
        else:
            queue.add(state_dir, name)
            notify_failure(
                "BackupDaemon — Snapshot Failed",
                f"Job '{name}' failed to back up. Queued for next startup. Check the log.",
            )

    logger.info("Shutdown backup pass complete.")


# ------------------------------------------------------------------ #
#  Monthly handler
# ------------------------------------------------------------------ #

def run_monthly(config: dict, logger: logging.Logger) -> None:
    """
    Forced snapshot of every job regardless of change detection.
    Called by Windows Task Scheduler on the 1st of each month.
    Snapshots are labelled _C (content changed) or _U (unchanged)
    so you can tell at a glance whether the month had new content.
    """
    samba_root = config["samba_root"]
    state_dir  = Path(config["state_dir"])
    jobs       = config["jobs"]
    reachable  = _share_reachable(samba_root)

    logger.info("Monthly forced backup — snapshotting all jobs regardless of changes")

    if not reachable:
        logger.warning("Samba share not reachable: %s", samba_root)
        notify_failure(
            "BackupDaemon — Monthly Backup Failed",
            f"Could not reach {samba_root} for monthly backup. Try running manually.",
        )
        return

    for job in jobs:
        name    = job["name"]
        changed = change_detect.has_changed(job, state_dir)
        label   = "C" if changed else "U"

        result = take_snapshot(job, samba_root, label=label)
        if result:
            change_detect.save_state(job, state_dir)
            queue.remove(state_dir, name)
        else:
            notify_failure(
                "BackupDaemon — Monthly Snapshot Failed",
                f"Job '{name}' failed during monthly backup. Check the log.",
            )

    logger.info("Monthly backup pass complete.")


# ------------------------------------------------------------------ #
#  Startup handler
# ------------------------------------------------------------------ #

def run_startup(config: dict, logger: logging.Logger) -> None:
    samba_root = config["samba_root"]
    state_dir  = Path(config["state_dir"])
    pending    = queue.load(state_dir)

    # ------------------------------------------------------------------ #
    # 1. Process Offline Queue (Only if there are actually pending jobs)
    # ------------------------------------------------------------------ #
    if pending:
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
    else:
        logger.info("No queued jobs to process.")

    # ------------------------------------------------------------------ #
    # 2. Login Synchronization Pass (Runs every single time you boot)
    # ------------------------------------------------------------------ #
    logger.info("Starting login synchronization pass...")
    local_buffer = config.get("local_buffer")

    if _share_reachable(samba_root):
        logger.info("Server detected. Syncing remote warm buffer to local storage...")
        cmd = ["robocopy", samba_root, local_buffer, "/E", "/XO", "/R:0", "/W:0"]
        subprocess.run(cmd, shell=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        logger.info("Local warm buffer mirror sync complete.")
    else:
        logger.warning("Server unreachable at login. Skipping warm buffer sync pass.")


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
    mode.add_argument("--monthly",  action="store_true")
    args = parser.parse_args()

    config = _load_config(Path(args.config))
    _setup_logging(config.get("log_file"))
    logger = logging.getLogger(__name__)

    if args.shutdown:
        run_shutdown(config, logger)
    elif args.startup:
        run_startup(config, logger)
    elif args.monthly:
        run_monthly(config, logger)


if __name__ == "__main__":
    main()