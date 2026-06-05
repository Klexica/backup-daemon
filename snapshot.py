"""
snapshot.py — Snapshot engine (file-targeted, optionally compressed)

Collects files matched by job['files'] entries (folder paths or globs),
writes them as either a timestamped folder or a .zip on the Samba share.
No pruning — snapshots accumulate indefinitely. Clean up manually.
"""

import logging
import shutil
import zipfile
from datetime import datetime
from pathlib import Path

logger = logging.getLogger(__name__)


def take_snapshot(job: dict, samba_root: str, label: str | None = None) -> Path | None:
    """
    Copy/zip matched files from job['source'] into a timestamped snapshot.

    compress = false (default):  <dest_root>/Snapshot_<timestamp>[_<label>]/
    compress = true:             <dest_root>/Snapshot_<timestamp>[_<label>].zip

    label is appended when provided, e.g.:
        Snapshot_2025-06-01_22-14-03_monthly_changed.zip
        Snapshot_2025-06-01_22-14-03_monthly_unchanged.zip
        Snapshot_2025-06-08_21-55-12.zip   <- regular, no label

    Returns the snapshot Path on success, None on failure.
    """
    source    = Path(job["source"])
    dest_root = Path(samba_root) / job["name"]
    timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    stem      = f"Snapshot_{timestamp}" + (f"_{label}" if label else "")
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
        return _write_zip(job, matched, dest_root, stem)
    else:
        return _write_folder(job, matched, dest_root, stem)


# ------------------------------------------------------------------ #
#  Writers
# ------------------------------------------------------------------ #

def _write_zip(job: dict, matched: list, dest_root: Path, stem: str) -> Path | None:
    dest_zip = dest_root / f"{stem}.zip"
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
    return dest_zip


def _write_folder(job: dict, matched: list, dest_root: Path, stem: str) -> Path | None:
    dest_folder = dest_root / stem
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
    return dest_folder


# ------------------------------------------------------------------ #
#  Helpers
# ------------------------------------------------------------------ #

def _collect_files(job: dict, source: Path) -> list[tuple[Path, Path]]:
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