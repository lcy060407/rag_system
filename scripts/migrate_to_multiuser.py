#!/usr/bin/env python3
"""Back up legacy data, create the initial admin, and migrate without reindexing."""
from __future__ import annotations

import argparse
import getpass
import json
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.config import (
    APP_DATA_DIR,
    BASE_DIR,
    METADATA_DB_PATH,
    OUTPUT_DIR,
    RAG_STORAGE_DIR,
    UPLOAD_DIR,
    load_runtime_config,
)
from backend.core.user_context import user_data_dir
from backend.services.auth_service import create_initial_admin


def _copy_legacy_data(backup_dir: Path) -> None:
    backup_dir.mkdir(parents=True, exist_ok=False)
    for source in (UPLOAD_DIR, OUTPUT_DIR, RAG_STORAGE_DIR):
        if source.exists():
            shutil.copytree(source, backup_dir / source.name)
    if METADATA_DB_PATH.exists():
        target = backup_dir / "app_data" / METADATA_DB_PATH.name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(METADATA_DB_PATH, target)


def _move_into_user(source: Path, destination: Path) -> bool:
    if not source.exists():
        return False
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        if destination.is_dir() and not any(destination.iterdir()):
            destination.rmdir()
        else:
            raise RuntimeError(
                f"Refusing to overwrite non-empty migration destination: {destination}"
            )
    shutil.move(str(source), str(destination))
    return True


def migrate(username: str, password: str, display_name: str) -> dict[str, object]:
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    backup_dir = BASE_DIR / "backups" / f"pre_multiuser_{timestamp}"
    _copy_legacy_data(backup_dir)

    admin, created = create_initial_admin(
        username=username,
        password=password,
        display_name=display_name,
    )
    admin_dir = user_data_dir(admin.id)
    moved: list[str] = []
    for source, name in (
        (UPLOAD_DIR, "uploads"),
        (OUTPUT_DIR, "output"),
        (RAG_STORAGE_DIR, "rag_storage"),
        (METADATA_DB_PATH, "app_data/metadata.sqlite3"),
    ):
        if _move_into_user(source, admin_dir / name):
            moved.append(name)

    marker = {
        "schema_version": 1,
        "migrated_at": datetime.now(timezone.utc).isoformat(),
        "admin_user_id": admin.id,
        "admin_username": admin.username,
        "admin_created": created,
        "backup_dir": str(backup_dir),
        "moved": moved,
        "reindexed": False,
    }
    APP_DATA_DIR.mkdir(parents=True, exist_ok=True)
    marker_path = APP_DATA_DIR / "multiuser_migration.json"
    marker_path.write_text(
        json.dumps(marker, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return marker


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Migrate existing RAG data to the initial website administrator."
    )
    parser.add_argument("--admin-username", required=True)
    parser.add_argument("--admin-display-name", required=True)
    args = parser.parse_args()
    password = getpass.getpass("Initial admin password (at least 8 characters): ")
    confirmation = getpass.getpass("Confirm initial admin password: ")
    if password != confirmation:
        print("Passwords do not match.", file=sys.stderr)
        return 2
    try:
        marker = migrate(args.admin_username, password, args.admin_display_name)
    except Exception as exc:
        print(f"Migration failed: {exc}", file=sys.stderr)
        print("The pre-migration backup has been preserved.", file=sys.stderr)
        return 1
    print(json.dumps(marker, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    load_runtime_config()
    raise SystemExit(main())
