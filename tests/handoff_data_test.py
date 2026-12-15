import importlib.util
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
import zipfile


spec = importlib.util.spec_from_file_location("handoff_data", Path(__file__).parents[1] / "scripts/handoff_data.py")
handoff = importlib.util.module_from_spec(spec)
spec.loader.exec_module(handoff)


class HandoffDataTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.source = self.base / "source"
        self.target = self.base / 'target with "quotes"'
        self.target.mkdir()
        for directory in handoff.DATA_DIRS:
            (self.source / directory).mkdir(parents=True)
        (self.source / "uploads/a.pdf").write_bytes(b"test pdf")
        (self.source / "output/image.png").write_bytes(b"image bytes")
        self.path = str(self.source / "output/image.png")
        self.record = {"file_path": self.path, "vector": [0.25, -0.5], "id": "fixed-id"}
        (self.source / "rag_storage/vdb_chunks.json").write_text(json.dumps(self.record))
        (self.source / "rag_storage/graph.graphml").write_text(f'<graphml><data>{self.path}</data></graphml>')
        (self.source / ".env").write_text("SECRET=do-not-export")
        (self.source / "app_data/deployment").mkdir()
        (self.source / "app_data/deployment/old.env").write_text("OLD_SECRET=do-not-export")
        with sqlite3.connect(self.source / "app_data/metadata.sqlite3") as db:
            db.execute("CREATE TABLE messages (id TEXT, sources_json TEXT)")
            db.execute("INSERT INTO messages VALUES (?, ?)", ("message-id", json.dumps(self.record)))
        self.archive = self.base / "snapshot.zip"
        handoff.export_data(self.source, self.archive)

    def test_round_trip_preserves_vectors_images_history_and_relocates_paths(self):
        # A code checkout already includes the original tracked PDF fixtures.
        (self.target / "uploads").mkdir()
        (self.target / "uploads/a.pdf").write_bytes(b"test pdf")
        handoff.restore_data(self.archive, self.target)
        restored = json.loads((self.target / "rag_storage/vdb_chunks.json").read_text())
        self.assertEqual(restored["vector"], self.record["vector"])
        self.assertEqual(restored["id"], "fixed-id")
        self.assertEqual(Path(restored["file_path"]).read_bytes(), b"image bytes")
        with sqlite3.connect(self.target / "app_data/metadata.sqlite3") as db:
            row = db.execute("SELECT id, sources_json FROM messages").fetchone()
            self.assertEqual(row[0], "message-id")
            self.assertEqual(json.loads(row[1]), restored)
        tree = handoff.ET.parse(self.target / "rag_storage/graph.graphml")
        self.assertEqual(tree.find("data").text, restored["file_path"])
        self.assertFalse((self.target / ".env").exists())
        self.assertFalse((self.target / "app_data/deployment").exists())
        with self.assertRaisesRegex(ValueError, "already contains"):
            handoff.restore_data(self.archive, self.target)

    def test_conflicting_upload_is_not_overwritten(self):
        (self.target / "uploads").mkdir()
        (self.target / "uploads/a.pdf").write_bytes(b"different document")
        with self.assertRaisesRegex(ValueError, "overwrite"):
            handoff.restore_data(self.archive, self.target)
        self.assertEqual((self.target / "uploads/a.pdf").read_bytes(), b"different document")
        self.assertFalse((self.target / "app_data").exists())

    def test_corrupt_snapshot_is_rejected_before_writing_target(self):
        corrupt = self.base / "corrupt.zip"
        with zipfile.ZipFile(self.archive) as original, zipfile.ZipFile(corrupt, "w") as output:
            for name in original.namelist():
                output.writestr(name, b"changed" if name.endswith("a.pdf") else original.read(name))
        with self.assertRaisesRegex(ValueError, "Checksum mismatch"):
            handoff.restore_data(corrupt, self.target)
        self.assertEqual(list(self.target.iterdir()), [])

    def test_archive_traversal_is_rejected(self):
        unsafe = self.base / "unsafe.zip"
        manifest = {"version": 1, "files": {"../escape": {}, "app_data/metadata.sqlite3": {}}}
        with zipfile.ZipFile(unsafe, "w") as output:
            output.writestr("manifest.json", json.dumps(manifest))
        with self.assertRaisesRegex(ValueError, "Unsafe archive path"):
            handoff.restore_data(unsafe, self.target)


if __name__ == "__main__":
    unittest.main()
