"""Local snapshot backup & SHA-256-verified restoration drill script.

Usage:
    python scripts/backup_and_restore.py backup --source ./backend/data --dest ./backups/snap1
    python scripts/backup_and_restore.py restore --backup ./backups/snap1 --target ./tmp_restore_test
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import time
from datetime import UTC, datetime
from pathlib import Path


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def do_backup(source: Path, dest: Path) -> None:
    t0 = time.perf_counter()
    if not source.exists():
        raise FileNotFoundError(f"Source directory not found: {source}")
    dest.mkdir(parents=True, exist_ok=True)
    files_manifest: dict[str, str] = {}
    for src_file in sorted(p for p in source.rglob("*") if p.is_file()):
        rel = src_file.relative_to(source).as_posix()
        target_file = dest / rel
        target_file.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src_file, target_file)
        files_manifest[rel] = _sha256_file(target_file)
    manifest = {
        "created_at_utc": datetime.now(UTC).isoformat(),
        "file_count": len(files_manifest),
        "checksums_sha256": files_manifest,
    }
    (dest / "backup.manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    print(f"Backup complete: {len(files_manifest)} files -> {dest} ({elapsed_ms} ms)")


def do_restore(backup: Path, target: Path) -> None:
    t0 = time.perf_counter()
    manifest_path = backup / "backup.manifest.json"
    if not manifest_path.exists():
        raise FileNotFoundError(f"Missing manifest: {manifest_path}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    target.mkdir(parents=True, exist_ok=True)
    for rel, expected_hash in manifest["checksums_sha256"].items():
        src = backup / rel
        if not src.exists():
            raise RuntimeError(f"Backup missing file listed in manifest: {rel}")
        actual = _sha256_file(src)
        if actual != expected_hash:
            raise RuntimeError(f"Checksum mismatch for {rel}: expected {expected_hash}, got {actual}")
        dst = target / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        if _sha256_file(dst) != expected_hash:
            raise RuntimeError(f"Post-restore verification failed for {rel}")
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    print(f"Restore verified: {len(manifest['checksums_sha256'])} files -> {target} ({elapsed_ms} ms)")


def main() -> None:
    parser = argparse.ArgumentParser(description="SHA-256 verified backup and restore utility.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_b = sub.add_parser("backup")
    p_b.add_argument("--source", required=True, type=Path)
    p_b.add_argument("--dest", required=True, type=Path)
    p_r = sub.add_parser("restore")
    p_r.add_argument("--backup", required=True, type=Path)
    p_r.add_argument("--target", required=True, type=Path)
    args = parser.parse_args()
    if args.cmd == "backup":
        do_backup(args.source, args.dest)
    else:
        do_restore(args.backup, args.target)


if __name__ == "__main__":
    main()
