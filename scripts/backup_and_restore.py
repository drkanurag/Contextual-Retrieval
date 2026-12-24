"""Consistent database backup (SQLite online backup API + SHA-256 manifest) and restore utility."""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sqlite3
import time
from datetime import UTC, datetime
from pathlib import Path


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _sqlite_consistent_backup(src_db: Path, dst_db: Path) -> None:
    """Use SQLite's online backup API for transactionally consistent snapshots."""
    dst_db.parent.mkdir(parents=True, exist_ok=True)
    src_conn = sqlite3.connect(str(src_db))
    dst_conn = sqlite3.connect(str(dst_db))
    try:
        src_conn.backup(dst_conn)
        check = dst_conn.execute("PRAGMA integrity_check;").fetchone()
        if not check or check[0] != "ok":
            raise RuntimeError(f"SQLite integrity check failed on backup: {check}")
    finally:
        dst_conn.close()
        src_conn.close()


def do_backup(source: Path, dest: Path) -> None:
    t0 = time.perf_counter()
    if not source.exists():
        raise FileNotFoundError(f"Source directory not found: {source}")
    dest.mkdir(parents=True, exist_ok=True)
    files_manifest: dict[str, str] = {}
    for src_file in sorted(p for p in source.rglob("*") if p.is_file()):
        # Skip transient SQLite WAL/SHM files because `.db` is captured via online backup API
        if src_file.name.endswith(("-wal", "-shm", "-journal")):
            continue
        rel = src_file.relative_to(source).as_posix()
        target_file = dest / rel
        target_file.parent.mkdir(parents=True, exist_ok=True)
        if src_file.suffix.lower() in (".db", ".sqlite", ".sqlite3"):
            _sqlite_consistent_backup(src_file, target_file)
        else:
            shutil.copy2(src_file, target_file)
        files_manifest[rel] = _sha256_file(target_file)
    manifest = {
        "created_at_utc": datetime.now(UTC).isoformat(),
        "backup_method": "sqlite_online_backup_plus_sha256",
        "file_count": len(files_manifest),
        "checksums_sha256": files_manifest,
    }
    (dest / "backup.manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    print(f"Consistent backup complete: {len(files_manifest)} files -> {dest} ({elapsed_ms} ms)")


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
            raise RuntimeError(f"Checksum mismatch for {rel}")
        dst = target / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        if dst.suffix.lower() in (".db", ".sqlite", ".sqlite3"):
            conn = sqlite3.connect(str(dst))
            try:
                res = conn.execute("PRAGMA integrity_check;").fetchone()
                if not res or res[0] != "ok":
                    raise RuntimeError(f"Restored SQLite integrity check failed for {rel}: {res}")
            finally:
                conn.close()
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    print(f"Restore & integrity verified: {len(manifest['checksums_sha256'])} files -> {target} ({elapsed_ms} ms)")


def main() -> None:
    parser = argparse.ArgumentParser(description="Transactionally consistent SQLite/file backup & restore drill.")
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
