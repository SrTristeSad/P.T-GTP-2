import importlib.util
import sqlite3
import tempfile
import unittest
import zipfile
from pathlib import Path

spec = importlib.util.spec_from_file_location("backup_data", Path(__file__).resolve().parents[1] / "deploy" / "backup_data.py")
backup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(backup)


class BackupTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.data = self.root / "data"
        for name in ("inputs/nested", "outputs", "tokenizers", "scratch"):
            (self.data / name).mkdir(parents=True)
        (self.data / "inputs/nested/story.txt").write_text("Olá, mundo!", encoding="utf-8")
        (self.data / "inputs/.temporary").write_text("not portable", encoding="utf-8")
        (self.data / "scratch/old").write_text("temporary", encoding="utf-8")
        (self.data / "outputs/train.jsonl").write_text('{"text":"Olá"}\n', encoding="utf-8")
        (self.data / "tokenizers/sample.json").write_text("{}", encoding="utf-8")
        self.config = self.root / "server.env"
        self.config.write_text("PTGTP_DATA_DIR=/var/lib/ptgtp\nPTGTP_ADMIN_PASSWORD=example_password_not_a_secret_123\n", encoding="ascii")
        db = sqlite3.connect(self.data / "jobs.sqlite")
        try:
            db.execute("CREATE TABLE jobs(id TEXT, state TEXT, sources TEXT, options TEXT, report TEXT, cancel INTEGER, created TEXT, done INTEGER, total INTEGER, error TEXT)")
            db.execute("INSERT INTO jobs(id,state) VALUES('example','completed')")
            db.execute("CREATE TABLE worker_health(id INTEGER)")
            db.execute("INSERT INTO worker_health VALUES(1)")
            db.commit()
        finally:
            db.close()
        self.archive = self.root / "backup.zip"

    def make(self):
        backup.create(self.data, self.config, self.archive)

    def test_roundtrip(self):
        self.make()
        summary = backup.verify_or_extract(self.archive)
        self.assertEqual(summary["files"], 5)
        stage = self.root / "stage"
        stage.mkdir()
        backup.verify_or_extract(self.archive, stage)
        for relative in ("inputs/nested/story.txt", "outputs/train.jsonl", "tokenizers/sample.json"):
            self.assertEqual((stage / "data" / relative).read_bytes(), (self.data / relative).read_bytes())
        self.assertFalse((stage / "data/scratch").exists())
        self.assertFalse((stage / "data/inputs/.temporary").exists())
        self.assertEqual((stage / "config/server.env").read_bytes(), self.config.read_bytes())
        db = sqlite3.connect(stage / "data/jobs.sqlite")
        try:
            self.assertEqual(db.execute("SELECT state FROM jobs").fetchone()[0], "completed")
            self.assertEqual(db.execute("SELECT count(*) FROM worker_health").fetchone()[0], 0)
        finally:
            db.close()
        with self.assertRaises(FileExistsError):
            self.make()

    def test_refuses_active_queue(self):
        db = sqlite3.connect(self.data / "jobs.sqlite")
        try:
            db.execute("UPDATE jobs SET state='running'")
            db.commit()
        finally:
            db.close()
        with self.assertRaises(ValueError):
            self.make()
        self.assertFalse(self.archive.exists())

    def test_tampered_file(self):
        self.make()
        broken = self.root / "broken.zip"
        with zipfile.ZipFile(self.archive) as original, zipfile.ZipFile(broken, "w") as out:
            for item in original.infolist():
                raw = original.read(item)
                if item.filename == "data/inputs/nested/story.txt":
                    raw = b"X" * len(raw)
                out.writestr(item.filename, raw)
        with self.assertRaises(ValueError):
            backup.verify_or_extract(broken)

    def test_rejects_traversal_and_symlink(self):
        for name in ("../escape", "data/inputs/../../escape", "/etc/passwd", "data/inputs/a\\b"):
            with self.subTest(name=name):
                path = self.root / "invalid.zip"
                with zipfile.ZipFile(path, "w") as out:
                    out.writestr(name, b"bad")
                    out.writestr("manifest.json", "{}")
                with self.assertRaises(ValueError):
                    backup.verify_or_extract(path)
        path = self.root / "link.zip"
        with zipfile.ZipFile(path, "w") as out:
            info = zipfile.ZipInfo("data/inputs/link")
            info.create_system = 3
            info.external_attr = 0o120777 << 16
            out.writestr(info, "elsewhere")
            out.writestr("manifest.json", "{}")
        with self.assertRaises(ValueError):
            backup.verify_or_extract(path)

    def test_unsafe_config_and_nonempty_stage(self):
        with self.assertRaises(ValueError):
            backup.config_bytes(self.config.read_bytes() + b"LD_PRELOAD=/tmp/evil.so\n")
        self.make()
        stage = self.root / "existing"
        stage.mkdir()
        original = stage / "original.txt"
        original.write_text("preserve", encoding="utf-8")
        with self.assertRaises(ValueError):
            backup.verify_or_extract(self.archive, stage)
        self.assertEqual(original.read_text(encoding="utf-8"), "preserve")
