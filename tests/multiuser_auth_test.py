from __future__ import annotations

import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.testclient import TestClient

from backend.api.auth_middleware import authenticate_request
from backend.core.ids import chat_task_key, safe_document_key
from backend.core.paths import document_path, lightrag_workspace
from backend.core.runtime import runtime_cache_key
from backend.core.user_context import (
    current_metadata_db_path,
    current_upload_dir,
    get_current_user,
    reset_shared_dirs_cache,
    shared_upload_dir,
    use_user,
    user_data_dir,
)
from backend.services import auth_service
from backend.services.profile_service import get_profile
from backend.storage import sqlite
from scripts import migrate_to_multiuser as migration


class MultiUserTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tempdir = tempfile.TemporaryDirectory()
        self.root = Path(self.tempdir.name)
        app_data = self.root / "app_data"
        self.patches = [
            patch.object(auth_service, "APP_DATA_DIR", app_data),
            patch.object(auth_service, "AUTH_DB_PATH", app_data / "auth.sqlite3"),
            patch("backend.core.user_context.APP_DATA_DIR", app_data),
            patch.object(sqlite, "APP_DATA_DIR", self.root / "legacy_app_data"),
            patch.object(
                sqlite, "METADATA_DB_PATH", self.root / "legacy_app_data/metadata.sqlite3"
            ),
            patch.dict(os.environ, {"AUTH_INVITE_CODE": "test-invite-code"}, clear=False),
        ]
        for active_patch in self.patches:
            active_patch.start()
        reset_shared_dirs_cache()

    def tearDown(self) -> None:
        reset_shared_dirs_cache()
        for active_patch in reversed(self.patches):
            active_patch.stop()
        self.tempdir.cleanup()

    def create_admin(self, username: str = "admin"):
        return auth_service.create_user(
            username=username,
            password="admin-password",
            display_name="管理员",
            role="admin",
            legacy_workspace=True,
        )

    def test_invite_registration_login_expiry_and_logout(self) -> None:
        with self.assertRaises(HTTPException) as invalid_invite:
            auth_service.register(
                username="student01",
                password="student-password",
                display_name="学生一",
                invite_code="wrong",
            )
        self.assertEqual(invalid_invite.exception.status_code, 403)

        response = auth_service.register(
            username="Student01",
            password="student-password",
            display_name="学生一",
            invite_code="test-invite-code",
        )
        self.assertEqual(response.user.role, "user")
        self.assertNotIn("student-password", json.dumps(response.model_dump()))
        with auth_service.auth_connection() as connection:
            stored = connection.execute("SELECT * FROM sessions").fetchone()
            user_row = connection.execute("SELECT * FROM users").fetchone()
        self.assertNotEqual(stored["token_hash"], response.token)
        self.assertNotIn(response.token, dict(stored).values())
        self.assertNotIn("student-password", user_row["password_hash"])

        authenticated = auth_service.authenticate_token(response.token)
        self.assertIsNotNone(authenticated)
        self.assertEqual(authenticated[0].id, response.user.id)
        with self.assertRaises(HTTPException):
            auth_service.register(
                username="student01",
                password="another-password",
                display_name="重复用户",
                invite_code="test-invite-code",
            )
        with self.assertRaises(HTTPException) as wrong_password:
            auth_service.login(username="STUDENT01", password="incorrect")
        self.assertEqual(wrong_password.exception.status_code, 401)

        expiring_session = auth_service.login(
            username="student01", password="student-password"
        )
        with auth_service.auth_connection() as connection:
            connection.execute(
                "UPDATE sessions SET expires_at = ? WHERE token_hash = ?",
                ("2000-01-01T00:00:00+00:00", auth_service._token_hash(expiring_session.token)),
            )
        self.assertIsNone(auth_service.authenticate_token(expiring_session.token))
        with auth_service.auth_connection() as connection:
            expired_rows = connection.execute(
                "SELECT * FROM sessions WHERE token_hash = ?",
                (auth_service._token_hash(expiring_session.token),),
            ).fetchall()
        self.assertEqual(expired_rows, [])

        auth_service.logout(authenticated[1])
        self.assertIsNone(auth_service.authenticate_token(response.token))

    def test_same_request_id_has_distinct_task_keys_for_each_user(self) -> None:
        admin = self.create_admin()
        student = auth_service.create_user(
            username="student01",
            password="student-password",
            display_name="学生一",
        )
        request_id = "same-browser-request-id"
        self.assertNotEqual(
            chat_task_key(admin.id, request_id),
            chat_task_key(student.id, request_id),
        )
        self.assertEqual(chat_task_key(None, request_id), request_id)

    def test_same_filename_profiles_paths_and_runtime_are_isolated(self) -> None:
        admin = self.create_admin()
        student = auth_service.create_user(
            username="student01",
            password="student-password",
            display_name="学生一",
        )
        with use_user(admin):
            admin_personal_upload = current_upload_dir()
            admin_personal_upload.mkdir(parents=True, exist_ok=True)
            admin_profile = get_profile()
            admin_workspace = lightrag_workspace("同名教材.pdf")
            admin_runtime_key = runtime_cache_key("同名教材.pdf")
            with sqlite.metadata_connection() as connection:
                connection.execute(
                    "INSERT INTO conversations (id,profile_id,title,created_at,updated_at) VALUES ('admin-conv','default','管理员对话','now','now')"
                )
            self.assertTrue(current_metadata_db_path().exists())

        # The course document library is shared: an administrator publishes the
        # PDF once and every account reads the same physical library.
        shared_upload = shared_upload_dir()
        self.assertEqual(shared_upload, user_data_dir(admin.id) / "uploads")
        (shared_upload / "同名教材.pdf").write_bytes(b"shared-course-pdf")

        with use_user(student):
            student_personal_upload = current_upload_dir()
            student_personal_upload.mkdir(parents=True, exist_ok=True)
            self.assertNotEqual(admin_personal_upload, student_personal_upload)
            # The shared PDF is visible to every account.
            shared_pdf = document_path("同名教材.pdf")
            self.assertEqual(shared_pdf.read_bytes(), b"shared-course-pdf")
            student_profile = get_profile()
            student_workspace = lightrag_workspace("同名教材.pdf")
            student_runtime_key = runtime_cache_key("同名教材.pdf")
            with sqlite.metadata_connection() as connection:
                admin_rows = connection.execute(
                    "SELECT * FROM conversations WHERE id = 'admin-conv'"
                ).fetchall()
            self.assertEqual(admin_rows, [])

        self.assertEqual(admin_profile.display_name, "管理员")
        self.assertEqual(student_profile.display_name, "学生一")
        # Workspace names carry no per-user prefix so all accounts hit the
        # same LightRAG indexes.
        self.assertEqual(admin_workspace, student_workspace)
        self.assertEqual(admin_workspace, safe_document_key("同名教材.pdf"))
        self.assertNotEqual(admin_runtime_key, student_runtime_key)
        self.assertTrue(str(admin_personal_upload).startswith(str(user_data_dir(admin.id))))
        self.assertTrue(str(student_personal_upload).startswith(str(user_data_dir(student.id))))

    def test_shared_dirs_fall_back_to_global_locations_without_legacy_owner(self) -> None:
        import backend.core.user_context as user_context

        self.assertIsNone(auth_service.get_user_by_username("anyone"))
        self.assertEqual(shared_upload_dir(), user_context.UPLOAD_DIR)
        self.assertIsNone(auth_service.get_user_by_id("anyone"))

    def test_only_admin_can_upload_or_process_shared_documents(self) -> None:
        from backend.api.permissions import require_admin

        admin = self.create_admin()
        student = auth_service.create_user(
            username="student01",
            password="student-password",
            display_name="学生一",
        )
        with use_user(student):
            with self.assertRaises(HTTPException) as forbidden:
                require_admin("上传共享文档")
            self.assertEqual(forbidden.exception.status_code, 403)
            self.assertIn("仅管理员", forbidden.exception.detail)
        with use_user(admin):
            self.assertEqual(require_admin("上传共享文档").id, admin.id)

    def test_http_middleware_protects_business_routes_and_keeps_cors(self) -> None:
        admin = self.create_admin()
        login = auth_service.login(username="admin", password="admin-password")
        app = FastAPI()
        app.middleware("http")(authenticate_request)
        app.add_middleware(
            CORSMiddleware,
            allow_origins=["https://www.ragedu.top"],
            allow_methods=["*"],
            allow_headers=["*"],
        )

        @app.get("/api/health")
        async def health():
            return {"ok": True}

        @app.get("/api/private")
        async def private():
            user = get_current_user()
            return {"user_id": user.id if user else None}

        client = TestClient(app)
        self.assertEqual(client.get("/api/health").status_code, 200)
        unauthorized = client.get(
            "/api/private", headers={"Origin": "https://www.ragedu.top"}
        )
        self.assertEqual(unauthorized.status_code, 401)
        self.assertEqual(
            unauthorized.headers.get("access-control-allow-origin"),
            "https://www.ragedu.top",
        )
        authorized = client.get(
            "/api/private", headers={"Authorization": f"Bearer {login.token}"}
        )
        self.assertEqual(authorized.status_code, 200)
        self.assertEqual(authorized.json()["user_id"], admin.id)
        self.assertEqual(
            client.get(
                "/api/private", headers={"Authorization": "Bearer invalid"}
            ).status_code,
            401,
        )

    def test_migration_backs_up_and_preserves_legacy_index_without_reindexing(self) -> None:
        uploads = self.root / "uploads"
        output = self.root / "output"
        rag_storage = self.root / "rag_storage"
        legacy_app_data = self.root / "legacy_app_data"
        uploads.mkdir()
        output.mkdir()
        rag_storage.mkdir()
        legacy_app_data.mkdir()
        pdf_bytes = b"existing-pdf"
        index_bytes = b"existing-lightrag-index"
        (uploads / "数据与算法.pdf").write_bytes(pdf_bytes)
        (output / "content.json").write_text("cached parse", encoding="utf-8")
        index_file = rag_storage / "documents/document-hash/kv_store.json"
        index_file.parent.mkdir(parents=True)
        index_file.write_bytes(index_bytes)
        metadata_file = legacy_app_data / "metadata.sqlite3"
        with sqlite3.connect(metadata_file) as connection:
            connection.execute("CREATE TABLE marker (value TEXT)")
            connection.execute("INSERT INTO marker VALUES ('legacy-profile')")

        extra_patches = [
            patch.object(migration, "BASE_DIR", self.root),
            patch.object(migration, "UPLOAD_DIR", uploads),
            patch.object(migration, "OUTPUT_DIR", output),
            patch.object(migration, "RAG_STORAGE_DIR", rag_storage),
            patch.object(migration, "APP_DATA_DIR", self.root / "app_data"),
            patch.object(migration, "METADATA_DB_PATH", metadata_file),
        ]
        for active_patch in extra_patches:
            active_patch.start()
        try:
            marker = migration.migrate("admin", "admin-password", "管理员")
        finally:
            for active_patch in reversed(extra_patches):
                active_patch.stop()

        admin = auth_service.get_user_by_username("admin")
        self.assertIsNotNone(admin)
        admin_dir = user_data_dir(admin.id)
        self.assertEqual((admin_dir / "uploads/数据与算法.pdf").read_bytes(), pdf_bytes)
        self.assertEqual((admin_dir / "output/content.json").read_text(), "cached parse")
        self.assertEqual(
            (admin_dir / "rag_storage/documents/document-hash/kv_store.json").read_bytes(),
            index_bytes,
        )
        self.assertTrue((admin_dir / "app_data/metadata.sqlite3").exists())
        self.assertFalse(uploads.exists())
        self.assertFalse(rag_storage.exists())
        backup_dir = Path(str(marker["backup_dir"]))
        self.assertEqual(
            (backup_dir / "rag_storage/documents/document-hash/kv_store.json").read_bytes(),
            index_bytes,
        )
        self.assertFalse(marker["reindexed"])
        self.assertTrue(admin.legacy_workspace)


if __name__ == "__main__":
    unittest.main()
