"""
snapshot.py — Snapshot engine (file-targeted, optionally compressed)

Collects files matched by job['files'] entries (folder paths or globs),
writes them as either a timestamped folder or a .zip on the Samba share,
then prunes old snapshots beyond job['keep'].

Set compress = true in a job's config to enable zip. Defaults to false.
"""

import logging
import shutil
import zipfile
from datetime import datetime
from pathlib import Path

logger = logging.getLogger(__name__)


def take_snapshot(job: dict, samba_root: str) -> Path | None:
    """
    Copy/zip matched files from job['source'] into a timestamped snapshot.

    compress = false (default):  <dest_root>/Snapshot_<timestamp>/
    compress = true:             <dest_root>/Snapshot_<timestamp>.zip

    Returns the snapshot Path on success, None on failure.
    """
    source    = Path(job["source"])
    dest_root = Path(samba_root) / job["name"]
    timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    compress  = job.get("compress", False)

    if not source.exists():
        logger.error("[%s] Source path does not exist: %s", job["name"], source)
        return None

    if not _ensure_dir(dest_root):
        logger.error("[%s] Samba destination not reachable: %s", job["name"], dest_root)
        return None

    matched = _collect_files(job, source)
    if not matched:
        logger.warning("[%s] No files matched — snapshot skipped", job["name"])
        return None

    if compress:
        return _write_zip(job, matched, dest_root, timestamp)
    else:
        return _write_folder(job, matched, dest_root, timestamp)


# ------------------------------------------------------------------ #
#  Writers
# ------------------------------------------------------------------ #

def _write_zip(job: dict, matched: list, dest_root: Path, timestamp: str) -> Path | None:
    dest_zip = dest_root / f"Snapshot_{timestamp}.zip"
    try:
        with zipfile.ZipFile(dest_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for abs_src, rel in matched:
                zf.write(abs_src, arcname=str(rel))
        size_kb = dest_zip.stat().st_size // 1024
        logger.info(
            "[%s] Snapshot complete: %d file(s), %d KB → %s",
            job["name"], len(matched), size_kb, dest_zip.name,
        )
    except Exception as e:
        logger.error("[%s] Snapshot failed: %s", job["name"], e)
        dest_zip.unlink(missing_ok=True)
        return None
    _prune_snapshots(dest_root, job["keep"], job["name"], zipped=True)
    return dest_zip


def _write_folder(job: dict, matched: list, dest_root: Path, timestamp: str) -> Path | None:
    dest_folder = dest_root / f"Snapshot_{timestamp}"
    try:
        for abs_src, rel in matched:
            out = dest_folder / rel
            out.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(abs_src, out)
        logger.info(
            "[%s] Snapshot complete: %d file(s) → %s",
            job["name"], len(matched), dest_folder.name,
        )
    except Exception as e:
        logger.error("[%s] Snapshot failed: %s", job["name"], e)
        shutil.rmtree(dest_folder, ignore_errors=True)
        return None
    _prune_snapshots(dest_root, job["keep"], job["name"], zipped=False)
    return dest_folder


# ------------------------------------------------------------------ #
#  Helpers
# ------------------------------------------------------------------ #

def _collect_files(job: dict, source: Path) -> list[tuple[Path, Path]]:
    """
    Return list of (absolute_path, relative_path) for all files to back up.
    Each entry in job["files"] is either a folder path or a glob pattern.
    """
    results: list[tuple[Path, Path]] = []
    seen: set[Path] = set()

    for entry in job["files"]:
        candidate = source / entry
        paths = (
            [p for p in candidate.rglob("*") if p.is_file()]
            if candidate.is_dir()
            else [p for p in source.glob(entry) if p.is_file()]
        )
        for abs_path in paths:
            if abs_path in seen:
                continue
            seen.add(abs_path)
            results.append((abs_path, abs_path.relative_to(source)))

    return results


def _ensure_dir(path: Path) -> bool:
    try:
        path.mkdir(parents=True, exist_ok=True)
        return True
    except OSError:
        return False


def _prune_snapshots(dest_root: Path, keep: int, job_name: str, zipped: bool) -> None:
    if zipped:
        snapshots = sorted(
            f for f in dest_root.iterdir()
            if f.is_file() and f.name.startswith("Snapshot_") and f.suffix == ".zip"
        )
        for old in snapshots[: max(0, len(snapshots) - keep)]:
            try:
                old.unlink()
                logger.info("[%s] Pruned old snapshot: %s", job_name, old.name)
            except Exception as e:
                logger.warning("[%s] Could not prune %s: %s", job_name, old.name, e)
    else:
        snapshots = sorted(
            d for d in dest_root.iterdir()
            if d.is_dir() and d.name.startswith("Snapshot_")
        )
        for old in snapshots[: max(0, len(snapshots) - keep)]:
            try:
                shutil.rmtree(old)
                logger.info("[%s] Pruned old snapshot: %s", job_name, old.name)
            except Exception as e:
                logger.warning("[%s] Could not prune %s: %s", job_name, old.name, e)