import importlib.util
import tempfile
import unittest
from pathlib import Path

SERVER_AVAILABLE = all(importlib.util.find_spec(name) for name in ("fastapi", "httpx", "filelock"))
if SERVER_AVAILABLE:
    from fastapi.testclient import TestClient
    from ptgtp.server import create_app
    from ptgtp.server_store import Store
    from ptgtp.server_worker import process_job


@unittest.skipUnless(SERVER_AVAILABLE, "Instale os extras server e server-test")
class ServerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.password = "test-password-not-a-production-secret"
        self.client = TestClient(create_app(self.root, self.password))
        self.addCleanup(self.client.close)
        self.auth = ("admin", self.password)
        self.headers = {"X-PTGTP-Request": "1"}

    def upload(self, name="a.txt", body=b"Hello!"):
        return self.client.post("/api/upload", params={"filename": name}, content=body,
                                auth=self.auth, headers=self.headers)

    def new_job(self):
        response = self.client.post("/api/jobs", json={"advanced": False, "quality": False},
                                    auth=self.auth, headers=self.headers)
        self.assertEqual(response.status_code, 202, response.text)
        return response.json()["id"]

    def test_auth_and_csrf(self):
        self.assertEqual(self.client.get("/").status_code, 401)
        self.assertEqual(self.client.get("/api/files", auth=("admin", "wrong")).status_code, 401)
        response = self.client.get("/", auth=self.auth)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertEqual(self.client.post("/api/jobs", json={}, auth=self.auth).status_code, 403)

    def test_upload_path_and_overwrite(self):
        self.assertEqual(self.upload("../escape.txt").status_code, 400)
        self.assertEqual(self.upload("script.py").status_code, 415)
        self.assertEqual(self.upload().status_code, 201)
        self.assertEqual(self.upload(body=b"changed").status_code, 409)
        self.assertEqual((self.root / "inputs" / "a.txt").read_bytes(), b"Hello!")
        self.assertFalse(list((self.root / "inputs").glob(".*.upload")))
        self.assertEqual(self.client.get("/api/files", params={"folder":"../"}, auth=self.auth).status_code, 400)

    def test_persistent_queue_and_authenticated_download(self):
        self.assertEqual(self.upload().status_code, 201)
        job_id = self.new_job()
        store = Store(self.root)
        job = store.claim()
        self.assertEqual(job["id"], job_id)
        self.assertIsNone(Store(self.root).claim())
        url = f"/api/jobs/{job_id}/download/train.jsonl"
        self.assertEqual(self.client.get(url, auth=self.auth).status_code, 404)
        process_job(store, job)
        self.assertEqual(Store(self.root).get(job_id)["state"], "completed")
        self.assertEqual(self.client.get(url).status_code, 401)
        self.assertEqual(self.client.get(url, auth=self.auth).content, b'{"text": "Hello!"}\n')

    def test_cancel_queued_job(self):
        self.assertEqual(self.upload().status_code, 201)
        job_id = self.new_job()
        response = self.client.post(f"/api/jobs/{job_id}/cancel", auth=self.auth, headers=self.headers)
        self.assertEqual(response.status_code, 200)
        store = Store(self.root)
        self.assertEqual(store.get(job_id)["state"], "cancelled")
        self.assertIsNone(store.claim())

    def test_missing_source_fails_without_output(self):
        self.assertEqual(self.upload().status_code, 201)
        job_id = self.new_job()
        (self.root / "inputs" / "a.txt").unlink()
        store = Store(self.root)
        process_job(store, store.claim())
        self.assertEqual(store.get(job_id)["state"], "failed")
        self.assertFalse(store.output_dir(job_id).exists())

    def test_worker_health_requires_auth_and_reports_release(self):
        self.assertEqual(self.client.get("/api/health").status_code, 401)
        empty = self.client.get("/api/health", auth=self.auth).json()
        self.assertIsNone(empty["worker"])
        store = Store(self.root)
        store.heartbeat("idle")
        data = self.client.get("/api/health", auth=self.auth).json()
        self.assertEqual(data["database"], "ok")
        self.assertEqual(data["worker"]["release"], data["release"])
        self.assertEqual(data["worker"]["state"], "idle")
        self.assertEqual(data["queued"], 0)
        self.assertLess(data["worker"]["age_seconds"], 20)

    def test_maintenance_blocks_mutations_only(self):
        marker = self.root / ".maintenance"
        marker.touch()
        self.assertEqual(self.upload().status_code, 503)
        self.assertEqual(self.client.get("/api/health", auth=self.auth).status_code, 200)
        marker.unlink()
        self.assertEqual(self.upload().status_code, 201)


    def test_worker_devices_only_from_matching_active_release(self):
        store = Store(self.root)
        store.publish_devices([("cpu", "CPU"), ("cuda:0", "GPU de teste")])
        self.assertEqual(self.client.get("/api/hardware", auth=self.auth).json(),
                         {"devices": [{"id": "cpu", "label": "CPU"}]})
        store.heartbeat("idle")
        self.assertEqual(self.client.get("/api/hardware", auth=self.auth).json()["devices"][1]["id"], "cuda:0")
        store.heartbeat("stopped")
        self.assertEqual(len(self.client.get("/api/hardware", auth=self.auth).json()["devices"]), 1)
        self.assertEqual(self.upload().status_code, 201)
        response = self.client.post("/api/jobs", json={"device": "cuda:0"},
                                    auth=self.auth, headers=self.headers)
        self.assertEqual(response.status_code, 400)

    def test_old_queue_options_still_work(self):
        self.assertEqual(self.upload().status_code, 201)
        store = Store(self.root)
        job_id = store.create(["a.txt"], {"split": False, "quality": False, "advanced": False})
        process_job(store, store.claim())
        self.assertEqual(store.get(job_id)["state"], "completed")

    def test_invalid_tokenizer_is_rejected(self):
        self.assertEqual(self.upload().status_code, 201)
        self.assertEqual(self.client.post("/api/tokenizers", content=b"not json",
                                          auth=self.auth, headers=self.headers).status_code, 400)
        self.assertEqual(self.client.get("/api/tokenizers", auth=self.auth).json(), [])
        for identifier in ("../escape", "0" * 64, None):
            response = self.client.post("/api/jobs",
                                        json={"advanced": False, "profile": "tokens", "tokenizer_id": identifier},
                                        auth=self.auth, headers=self.headers)
            self.assertEqual(response.status_code, 400)

    def test_real_tokenizer_pipeline(self):
        import hashlib
        import json
        try:
            from tokenizers import Tokenizer
            from tokenizers.models import WordLevel
            from tokenizers.pre_tokenizers import Whitespace
        except ImportError:
            self.skipTest("Instale tokenizers")
        tok = Tokenizer(WordLevel({"[UNK]": 0, "ola": 1, "mundo": 2}, unk_token="[UNK]"))
        tok.pre_tokenizer = Whitespace()
        raw = tok.to_str().encode()
        identifier = hashlib.sha256(raw).hexdigest()
        self.assertEqual(self.client.post("/api/tokenizers", content=raw,
                                          auth=self.auth).status_code, 403)
        for _ in range(2):
            response = self.client.post("/api/tokenizers", content=raw,
                                        auth=self.auth, headers=self.headers)
            self.assertEqual(response.status_code, 201)
            self.assertEqual(response.json()["id"], identifier)
        self.assertEqual(len(self.client.get("/api/tokenizers", auth=self.auth).json()), 1)
        self.assertEqual(self.client.get("/api/files", auth=self.auth).json()["entries"], [])
        self.assertEqual(self.upload(body=b"ola mundo ola").status_code, 201)
        response = self.client.post("/api/jobs", json={"advanced": False, "quality": False,
                                    "profile": "tokens", "tokenizer_id": identifier, "max_tokens": 2},
                                    auth=self.auth, headers=self.headers)
        self.assertEqual(response.status_code, 202, response.text)
        store = Store(self.root)
        job_id = response.json()["id"]
        process_job(store, store.claim())
        self.assertEqual(store.get(job_id)["state"], "completed")
        url = f"/api/jobs/{job_id}/download/"
        rows = [json.loads(line) for line in self.client.get(url+"train.jsonl", auth=self.auth).text.splitlines()]
        self.assertEqual([i for row in rows for i in row["input_ids"]], [1,2,1])
        manifest = self.client.get(url+"train.manifest.json", auth=self.auth).json()
        self.assertEqual(manifest["tokenizer_sha256"], identifier)


    def test_library_preview_save_and_revision(self):
        payload = {"title": "Teste", "category": "article", "text": "Publicidade\n\nContato: exemplo@example.com", "origin": "Manual", "clean": True}
        preview = self.client.post("/api/library/preview", json={"text": payload["text"], "category": "article"},
                                   auth=self.auth, headers=self.headers)
        self.assertEqual(preview.status_code, 200, preview.text)
        self.assertEqual(preview.json()["records"], ["Contato: [EMAIL]"])
        self.assertEqual(list((self.root / "inputs").iterdir()), [])
        created = self.client.post("/api/texts", json=payload, auth=self.auth, headers=self.headers)
        self.assertEqual(created.status_code, 201, created.text)
        path = created.json()["path"]
        url = "/api/library/document"
        doc = self.client.get(url, params={"path": path}, auth=self.auth).json()
        self.assertEqual(doc["text"], payload["text"])
        self.assertEqual(doc["cleaned_records"], preview.json()["records"])
        page = self.client.get("/api/library", auth=self.auth).json()
        self.assertEqual(page["total"], 1)
        self.assertEqual(page["items"][0]["title"], "Teste")
        self.assertNotIn("text", page["items"][0])
        revision = doc["revision"]
        changed = {**payload, "title": "Revisado", "clean": False, "revision": revision}
        result = self.client.put(url, params={"path": path}, json=changed,
                                 auth=self.auth, headers=self.headers)
        self.assertEqual(result.status_code, 200, result.text)
        latest = self.client.get(url, params={"path": path}, auth=self.auth).json()
        self.assertNotIn("cleaned_records", latest)
        self.assertNotEqual(latest["revision"], revision)
        self.assertEqual(self.client.put(url, params={"path": path}, json=changed,
                         auth=self.auth, headers=self.headers).status_code, 409)
        self.assertEqual(self.client.post("/api/library/delete", params={"path": path},
                         json={"revision": revision}, auth=self.auth, headers=self.headers).status_code, 409)
        self.assertEqual(self.client.post("/api/library/delete", params={"path": path},
                         json={"revision": latest["revision"]}, auth=self.auth, headers=self.headers).status_code, 200)
        self.assertFalse((self.root / "inputs" / path).exists())

    def test_library_active_job_protects_document(self):
        payload = {"title": "Original", "category": "other", "text": "Hello!"}
        created = self.client.post("/api/texts", json=payload, auth=self.auth, headers=self.headers)
        self.assertEqual(created.status_code, 201)
        path = created.json()["path"]
        url = "/api/library/document"
        revision = self.client.get(url, params={"path": path}, auth=self.auth).json()["revision"]
        job_id = self.new_job()
        store = Store(self.root)
        for state in ("queued", "running"):
            if state == "running":
                claimed = store.claim()
            self.assertEqual(self.client.put(url, params={"path": path},
                json={**payload, "title": "Mudança", "revision": revision},
                auth=self.auth, headers=self.headers).status_code, 409)
            self.assertEqual(self.client.post("/api/library/delete", params={"path": path},
                json={"revision": revision}, auth=self.auth, headers=self.headers).status_code, 409)
        process_job(store, claimed)
        self.assertEqual(store.get(job_id)["state"], "completed")
        self.assertEqual(self.client.post("/api/library/delete", params={"path": path},
            json={"revision": revision}, auth=self.auth, headers=self.headers).status_code, 200)

    def test_library_auth_csrf_traversal_and_ordinary_file(self):
        self.assertEqual(self.upload().status_code, 201)
        self.assertEqual(self.client.get("/api/library").status_code, 401)
        self.assertEqual(self.client.get("/api/library/document", params={"path": "../secret"},
                                          auth=self.auth).status_code, 404)
        self.assertEqual(self.client.get("/api/library/document", params={"path": "a.txt"},
                                          auth=self.auth).status_code, 404)
        self.assertEqual(self.client.post("/api/library/preview", json={"text": "Hello"},
                                          auth=self.auth).status_code, 403)
        self.assertEqual(self.client.post("/api/library/delete", params={"path":"a.txt"},
            json={"revision":"0"*64}, auth=self.auth, headers=self.headers).status_code, 400)
        self.assertTrue((self.root / "inputs" / "a.txt").exists())


    def test_storage_inventory_and_protected_purge(self):
        self.assertEqual(self.client.get("/api/storage").status_code, 401)
        self.assertEqual(self.upload().status_code, 201)
        job_id = self.new_job()
        url = "/api/results/" + job_id + "/purge"
        self.assertEqual(self.client.post(url, auth=self.auth, headers=self.headers).status_code, 409)
        store = Store(self.root)
        job = store.claim()
        self.assertEqual(self.client.post(url, auth=self.auth, headers=self.headers).status_code, 409)
        process_job(store, job)
        self.assertEqual(store.get(job_id)["state"], "completed")
        self.assertFalse(store.scratch_dir(job_id).exists())
        listing = self.client.get("/api/results", auth=self.auth).json()
        self.assertEqual(listing["total"], 1)
        self.assertGreater(listing["items"][0]["artifacts"]["train.jsonl"], 0)
        stats = self.client.get("/api/storage", auth=self.auth).json()
        self.assertEqual(stats["areas"]["inputs"]["bytes"], len(b"Hello!"))
        self.assertGreater(stats["areas"]["outputs"]["bytes"], 0)
        self.assertEqual(self.client.post(url, auth=self.auth).status_code, 403)
        self.assertEqual(self.client.post(url, auth=self.auth, headers=self.headers).status_code, 200)
        self.assertEqual(self.client.post(url, auth=self.auth, headers=self.headers).status_code, 200)
        self.assertEqual(store.get(job_id)["state"], "purged")
        self.assertEqual(store.get(job_id)["report"]["accepted"], 1)
        self.assertFalse(store.output_dir(job_id).exists())
        self.assertTrue((store.inputs / "a.txt").exists())
        self.assertEqual(self.client.get("/api/results", auth=self.auth).json()["total"], 0)
        self.assertEqual(self.client.get(f"/api/jobs/{job_id}/download/train.jsonl", auth=self.auth).status_code, 404)

    def test_low_disk_rejects_upload_and_admission(self):
        from unittest.mock import patch
        from ptgtp.server_storage import LowDiskSpace
        self.assertEqual(self.upload().status_code, 201)
        with patch("ptgtp.server.require_space", side_effect=LowDiskSpace("Sem espaço")):
            self.assertEqual(self.upload("b.txt").status_code, 507)
        self.assertFalse((self.root / "inputs" / "b.txt").exists())
        with patch("ptgtp.server_store.require_space", side_effect=LowDiskSpace("Sem espaço")):
            response = self.client.post("/api/jobs", json={"advanced": False}, auth=self.auth, headers=self.headers)
        self.assertEqual(response.status_code, 507)

    def test_purge_can_retry_after_filesystem_failure(self):
        from unittest.mock import patch
        self.assertEqual(self.upload().status_code, 201)
        job_id = self.new_job()
        store = Store(self.root)
        process_job(store, store.claim())
        url = "/api/results/" + job_id + "/purge"
        with patch("ptgtp.server_store.shutil.rmtree", side_effect=OSError("test")):
            self.assertEqual(self.client.post(url, auth=self.auth, headers=self.headers).status_code, 503)
        self.assertEqual(store.get(job_id)["state"], "purging")
        self.assertEqual(self.client.post(url, auth=self.auth, headers=self.headers).status_code, 200)
        self.assertEqual(store.get(job_id)["state"], "purged")

    def test_low_disk_during_job_preserves_original(self):
        from unittest.mock import patch
        from ptgtp.server_storage import LowDiskSpace
        self.assertEqual(self.upload().status_code, 201)
        job_id = self.new_job()
        store = Store(self.root)
        with patch("ptgtp.server_worker.require_space", side_effect=LowDiskSpace("Sem espaço")):
            process_job(store, store.claim())
        self.assertEqual(store.get(job_id)["state"], "failed")
        self.assertFalse(store.output_dir(job_id).exists())
        self.assertTrue((store.inputs / "a.txt").exists())


    def test_web_backup_requires_consent_and_auth(self):
        self.assertEqual(self.client.get("/api/backups").status_code, 401)
        self.assertEqual(self.client.post("/api/backups", json={"include_credentials": True},
                                          auth=self.auth).status_code, 403)
        self.assertEqual(self.client.post("/api/backups", json={"include_credentials": False},
                                          auth=self.auth, headers=self.headers).status_code, 422)

    def test_web_backup_queue_and_download(self):
        import io
        import zipfile
        from ptgtp.server_backups import BackupManager
        from ptgtp import backup_data
        self.assertEqual(self.upload().status_code, 201)
        response = self.client.post("/api/backups", json={"include_credentials": True},
                                    auth=self.auth, headers=self.headers)
        self.assertEqual(response.status_code, 202, response.text)
        identifier = response.json()["id"]
        store = Store(self.root)
        manager = BackupManager(store)
        self.assertTrue(manager.active())
        self.assertEqual(self.upload("b.txt").status_code, 409)
        self.assertEqual(self.client.post("/api/jobs", json={"advanced": False},
                                          auth=self.auth, headers=self.headers).status_code, 409)
        url = f"/api/backups/{identifier}/download"
        self.assertEqual(self.client.get(url, auth=self.auth).status_code, 404)
        self.assertEqual(manager.claim(), identifier)
        manager.process(identifier)
        self.assertEqual(manager.get(identifier)["state"], "ready")
        self.assertFalse(manager.path(identifier, ".request").exists())
        self.assertFalse(manager.active())
        self.assertEqual(self.client.get(url).status_code, 401)
        result = self.client.get(url, auth=self.auth)
        self.assertEqual(result.status_code, 200)
        with zipfile.ZipFile(io.BytesIO(result.content)) as archive:
            self.assertEqual(archive.read("data/inputs/a.txt"), b"Hello!")
            self.assertIn(self.password.encode(), archive.read("config/server.env"))
        backup_data.verify_or_extract(manager.path(identifier))
        stage = self.root / "restore-test"
        stage.mkdir()
        backup_data.verify_or_extract(manager.path(identifier), stage)
        import sqlite3
        from contextlib import closing
        with closing(sqlite3.connect(stage / "data/jobs.sqlite")) as db:
            self.assertIsNone(db.execute("SELECT 1 FROM sqlite_master WHERE name='web_backups'").fetchone())
        self.assertEqual(self.upload("b.txt").status_code, 201)
        self.assertEqual(self.client.post(f"/api/backups/{identifier}/delete",
                         auth=self.auth, headers=self.headers).status_code, 200)
        self.assertFalse(manager.path(identifier).exists())
        self.assertTrue((store.inputs / "a.txt").exists())

    def test_web_backup_refuses_active_dataset_job_and_can_cancel_queued(self):
        from ptgtp.server_backups import BackupManager
        self.assertEqual(self.upload().status_code, 201)
        job_id = self.new_job()
        request = {"include_credentials": True}
        self.assertEqual(self.client.post("/api/backups", json=request,
            auth=self.auth, headers=self.headers).status_code, 409)
        store = Store(self.root)
        store.cancel(job_id)
        response = self.client.post("/api/backups", json=request,
                                    auth=self.auth, headers=self.headers)
        self.assertEqual(response.status_code, 202)
        identifier = response.json()["id"]
        manager = BackupManager(store)
        self.assertTrue(manager.path(identifier, ".request").exists())
        self.assertEqual(self.client.post(f"/api/backups/{identifier}/delete",
            auth=self.auth, headers=self.headers).status_code, 200)
        self.assertFalse(manager.path(identifier, ".request").exists())
        self.assertIsNone(manager.claim())
        self.assertEqual(self.upload("b.txt").status_code, 201)

    def test_web_backup_recovery_clears_interrupted_request(self):
        from ptgtp.server_backups import BackupManager
        manager = BackupManager(Store(self.root))
        identifier = manager.request(self.password)
        self.assertEqual(manager.claim(), identifier)
        manager.path(identifier).write_bytes(b"partial")
        manager.recover()
        self.assertEqual(manager.get(identifier)["state"], "failed")
        self.assertFalse(manager.active())
        self.assertFalse(manager.path(identifier, ".request").exists())
        self.assertFalse(manager.path(identifier).exists())


    def test_json_body_limit_and_private_validation_response(self):
        from ptgtp.request_limits import JSON_LIMIT
        response = self.client.post("/api/texts", content=b"",
            auth=self.auth, headers={**self.headers, "Content-Length": str(JSON_LIMIT + 1)})
        self.assertEqual(response.status_code, 413)
        self.assertEqual(response.headers["cache-control"], "no-store")
        private_marker = "PRIVATE_TEST_CONTENT_NOT_TO_ECHO"
        response = self.client.post("/api/texts", json={"title": [private_marker], "text": "Example"},
                                    auth=self.auth, headers=self.headers)
        self.assertEqual(response.status_code, 422)
        self.assertNotIn(private_marker, response.text)

    def test_edit_document_low_disk_status(self):
        from unittest.mock import patch
        from ptgtp.server_storage import LowDiskSpace
        payload = {"title": "Original", "text": "Hello!", "category": "other"}
        response = self.client.post("/api/texts", json=payload, auth=self.auth, headers=self.headers)
        self.assertEqual(response.status_code, 201)
        path = response.json()["path"]
        url = "/api/library/document"
        doc = self.client.get(url, params={"path": path}, auth=self.auth).json()
        with patch("ptgtp.server.require_space", side_effect=LowDiskSpace("Sem espaço")):
            response = self.client.put(url, params={"path": path},
                json={**payload, "title": "Alterado", "revision": doc["revision"]},
                auth=self.auth, headers=self.headers)
        self.assertEqual(response.status_code, 507)
        self.assertEqual(self.client.get(url, params={"path": path}, auth=self.auth).json()["revision"],
                         doc["revision"])
