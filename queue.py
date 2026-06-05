"""
queue.py — Persistent job queue for when Samba is unreachable at shutdown.

Stores a simple JSON list of job names that need to be backed up
as soon as the share becomes available (i.e. next startup).

Queue file lives at: <state_dir>/pending_queue.json
"""

import json
import logging
from pathlib import Path

logger = logging.getLogger(__name__)
QUEUE_FILE = "pending_queue.json"


def load(state_dir: Path) -> list[str]:
    """Return list of queued job names."""
    p = state_dir / QUEUE_FILE
    if not p.exists():
        return []
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except (json.JSONDecodeError, OSError) as e:
        logger.warning("Could not read queue file: %s", e)
        return []


def add(state_dir: Path, job_name: str) -> None:
    """Add a job to the queue (idempotent — no duplicates)."""
    state_dir.mkdir(parents=True, exist_ok=True)
    current = load(state_dir)
    if job_name not in current:
        current.append(job_name)
        _save(state_dir, current)
        logger.info("Queued for next startup: %s", job_name)


def remove(state_dir: Path, job_name: str) -> None:
    """Remove a job from the queue after successful backup."""
    current = load(state_dir)
    updated = [n for n in current if n != job_name]
    if len(updated) != len(current):
        _save(state_dir, updated)


def clear(state_dir: Path) -> None:
    _save(state_dir, [])


def _save(state_dir: Path, data: list[str]) -> None:
    p = state_dir / QUEUE_FILE
    p.write_text(json.dumps(data, indent=2), encoding="utf-8")
