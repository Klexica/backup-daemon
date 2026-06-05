"""
change_detect.py — Determines whether a job's files have changed since the last backup.

Maintains a state file per job at:
    <state_dir>/<job_name>_state.json

The state file records either:
    mtime mode: { "relative/path/to/file": <last_modified_timestamp_float> }
    hash  mode: { "relative/path/to/file": "<sha256hex>" }

On each run, current state is compared against saved state.
If anything differs (new file, deleted file, modified file) → changed.
After a successful snapshot, call save_state() to update the record.
"""

import hashlib
import json
import logging
from pathlib import Path

logger = logging.getLogger(__name__)


# ------------------------------------------------------------------ #
#  Public API
# ------------------------------------------------------------------ #

def has_changed(job: dict, state_dir: Path) -> bool:
    """Return True if any tracked file has changed since the last backup."""
    current = _build_current_state(job)
    saved   = _load_state(job["name"], state_dir)

    if saved is None:
        logger.info("[%s] No previous state found — treating as changed", job["name"])
        return True

    if current != saved:
        _log_diff(job["name"], saved, current)
        return True

    logger.info("[%s] No changes detected — skipping", job["name"])
    return False


def save_state(job: dict, state_dir: Path) -> None:
    """Persist current file state after a successful snapshot."""
    state_dir.mkdir(parents=True, exist_ok=True)
    current = _build_current_state(job)
    state_path = _state_path(job["name"], state_dir)
    state_path.write_text(json.dumps(current, indent=2), encoding="utf-8")
    logger.debug("[%s] State saved (%d files tracked)", job["name"], len(current))


# ------------------------------------------------------------------ #
#  Internal
# ------------------------------------------------------------------ #

def _build_current_state(job: dict) -> dict:
    """Walk the job's file entries and build a {rel_path: value} dict.

    Each entry in job["files"] is either a folder (copied recursively)
    or a glob pattern (matched files only). Mirrors snapshot.py logic.
    """
    source  = Path(job["source"])
    mode    = job.get("detect", "mtime")
    state   = {}

    for entry in job["files"]:
        candidate = source / entry
        if candidate.is_dir():
            paths = [p for p in candidate.rglob("*") if p.is_file()]
        else:
            paths = [p for p in source.glob(entry) if p.is_file()]

        for abs_path in paths:
            rel = str(abs_path.relative_to(source))
            try:
                state[rel] = _fingerprint(abs_path, mode)
            except OSError as e:
                logger.warning("[%s] Could not read %s: %s", job["name"], rel, e)

    return state


def _fingerprint(path: Path, mode: str) -> float | str:
    if mode == "hash":
        return _sha256(path)
    # default: mtime
    return path.stat().st_mtime


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _state_path(job_name: str, state_dir: Path) -> Path:
    return state_dir / f"{job_name}_state.json"


def _load_state(job_name: str, state_dir: Path) -> dict | None:
    p = _state_path(job_name, state_dir)
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as e:
        logger.warning("Could not read state file %s: %s — treating as changed", p, e)
        return None


def _log_diff(job_name: str, saved: dict, current: dict) -> None:
    added   = set(current) - set(saved)
    removed = set(saved)   - set(current)
    changed = {k for k in current if k in saved and current[k] != saved[k]}

    if added:
        logger.info("[%s] New files:      %s", job_name, ", ".join(sorted(added)))
    if removed:
        logger.info("[%s] Deleted files:  %s", job_name, ", ".join(sorted(removed)))
    if changed:
        logger.info("[%s] Modified files: %s", job_name, ", ".join(sorted(changed)))
