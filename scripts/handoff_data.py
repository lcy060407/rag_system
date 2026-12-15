"""Export stopped-backend data, or restore it under a different project path.

Only the Python standard library is required. Model weights and secrets are excluded.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import sqlite3
import tempfile
from datetime import datetime, timezone
import xml.etree.ElementTree as ET
import zipfile


DATA_DIRS = ("uploads", "output", "rag_storage", "app_data")


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def export_data(root: Path, archive: Path) -> None:
    """Caller must stop all backend writers before taking this snapshot."""
    with tempfile.TemporaryDirectory(prefix="rag-export-") as temporary:
        db_copy = Path(temporary) / "metadata.sqlite3"
        with sqlite3.connect(f"{(root / 'app_data/metadata.sqlite3').as_uri()}?mode=ro", uri=True) as source:
            with sqlite3.connect(db_copy) as target:
                source.backup(target)
                if target.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                    raise ValueError("SQLite integrity check failed")
        files = {"app_data/metadata.sqlite3": db_copy}
        for directory in DATA_DIRS[:3]:
            for path in sorted((root / directory).rglob("*")):
                if path.is_symlink():
                    raise ValueError(f"Unexpected symlink in runtime data: {path}")
                if path.is_file() and not path.name.endswith(".lock"):
                    files[path.relative_to(root).as_posix()] = path
        manifest = {
            "version": 1,
            "source_root": str(root),
            "created_at": datetime.now(timezone.utc).isoformat(),
            "files": {},
        }
        with zipfile.ZipFile(archive, "x", compression=zipfile.ZIP_DEFLATED) as bundle:
            for name, path in files.items():
                data = path.read_bytes()
                manifest["files"][name] = {"sha256": digest(data), "mtime_ns": path.stat().st_mtime_ns}
                bundle.writestr(name, data)
            bundle.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))


def relocate(value, old: str, new: str):
    if isinstance(value, str):
        return value.replace(old + "/", new + "/")
    if isinstance(value, list):
        return [relocate(item, old, new) for item in value]
    if isinstance(value, dict):
        return {relocate(key, old, new): relocate(item, old, new) for key, item in value.items()}
    return value


def relocate_files(staging: Path, old: str, new: str) -> None:
    for directory in ("output", "rag_storage"):
        for path in (staging / directory).rglob("*"):
            if path.suffix == ".json":
                original = json.loads(path.read_text())
                updated = relocate(original, old, new)
                if updated != original:
                    path.write_text(json.dumps(updated, ensure_ascii=False), encoding="utf-8")
            elif path.suffix == ".graphml":
                tree = ET.parse(path)
                for element in tree.iter():
                    if element.text:
                        element.text = relocate(element.text, old, new)
                    element.attrib = relocate(element.attrib, old, new)
                tree.write(path, encoding="utf-8", xml_declaration=True)
            elif path.suffix == ".md":
                path.write_text(relocate(path.read_text(), old, new), encoding="utf-8")
    with sqlite3.connect(staging / "app_data/metadata.sqlite3") as db:
        tables = db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        for (table,) in tables:
            quoted = '"' + table.replace('"', '""') + '"'
            columns = db.execute(f"PRAGMA table_info({quoted})").fetchall()
            for _, column, kind, *_ in columns:
                if kind.upper() != "TEXT":
                    continue
                field = '"' + column.replace('"', '""') + '"'
                # JSON text must be decoded so paths containing quotes remain valid JSON.
                for rowid, value in db.execute(f"SELECT rowid, {field} FROM {quoted}").fetchall():
                    if not isinstance(value, str) or old + "/" not in value:
                        continue
                    try:
                        updated = json.dumps(relocate(json.loads(value), old, new), ensure_ascii=False)
                    except (ValueError, TypeError):
                        updated = relocate(value, old, new)
                    db.execute(f"UPDATE {quoted} SET {field}=? WHERE rowid=?", (updated, rowid))
        if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError("Restored SQLite integrity check failed")


def restore_data(archive: Path, root: Path) -> None:
    if not root.is_dir():
        raise ValueError("Extract the code package into the target project directory first")
    # Never merge into an active knowledge base or overwrite its history.
    for directory in DATA_DIRS[1:]:
        if (root / directory).exists():
            raise ValueError(f"Target already contains {directory}; restore into a fresh checkout")
    with zipfile.ZipFile(archive) as bundle, tempfile.TemporaryDirectory(prefix="rag-restore-", dir=root.parent) as temporary:
        manifest = json.loads(bundle.read("manifest.json"))
        if manifest.get("version") != 1 or "app_data/metadata.sqlite3" not in manifest["files"]:
            raise ValueError("Unsupported or incomplete snapshot")
        staging = Path(temporary)
        for name, info in manifest["files"].items():
            relative = PurePosixPath(name)
            if relative.is_absolute() or ".." in relative.parts or relative.parts[0] not in DATA_DIRS:
                raise ValueError(f"Unsafe archive path: {name}")
            data = bundle.read(name)
            if digest(data) != info["sha256"]:
                raise ValueError(f"Checksum mismatch: {name}")
            existing = root / name
            if existing.is_symlink() or (existing.exists() and (not existing.is_file() or existing.read_bytes() != data)):
                raise ValueError(f"Refusing to overwrite existing file: {name}")
            target = staging / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            os.utime(target, ns=(info["mtime_ns"], info["mtime_ns"]))
        if (root / "uploads").is_symlink():
            raise ValueError("Target uploads directory must not be a symlink")
        relocate_files(staging, manifest["source_root"], str(root))
        for directory in DATA_DIRS:
            source = staging / directory
            if not source.exists():
                continue
            if (root / directory).exists():
                for path in source.rglob("*"):
                    if path.is_file():
                        target = root / directory / path.relative_to(source)
                        target.parent.mkdir(parents=True, exist_ok=True)
                        if not target.exists():
                            shutil.copy2(path, target)
            else:
                source.rename(root / directory)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("export", "restore"))
    parser.add_argument("archive", type=Path)
    parser.add_argument("--project-root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--backend-stopped", action="store_true", help="Required for export: confirm all writers are stopped")
    args = parser.parse_args()
    if args.action == "export" and not args.backend_stopped:
        parser.error("Stop the backend, then supply --backend-stopped to obtain a consistent index snapshot")
    action = export_data if args.action == "export" else restore_data
    if args.action == "export":
        action(args.project_root.resolve(), args.archive.resolve())
    else:
        action(args.archive.resolve(), args.project_root.resolve())
    print(f"{args.action} completed: {args.archive}")


if __name__ == "__main__":
    main()
