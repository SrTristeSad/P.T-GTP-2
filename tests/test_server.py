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
