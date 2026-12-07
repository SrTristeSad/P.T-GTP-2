import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ptgtp.streaming import bounded_batches, bounded_lines, bounded_read, json_records
from ptgtp.dedup import ExactDuplicateIndex
from ptgtp.core import prepare


class StreamingTests(unittest.TestCase):
    def test_json_across_small_chunks(self):
        records = ["Olá, \"mundo\"", {"text": "a" * 100}, "Fim"]
        with patch("ptgtp.streaming.READ_CHARS", 7):
            self.assertEqual(list(json_records(io.StringIO(json.dumps(records, ensure_ascii=False)))), records)
            self.assertEqual(list(json_records(io.StringIO(' {"text":"Olá"} '))), [{"text": "Olá"}])
            self.assertEqual(list(json_records(io.StringIO(" [ ] "))), [])

    def test_reject_invalid_or_oversized(self):
        for raw in ('["a",]', '["a"', '["a"] extra', '["a" "b"]', '{"text":', '[1]'):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                list(json_records(io.StringIO(raw)))
        with self.assertRaises(ValueError):
            list(json_records(io.StringIO('["' + 'x' * 100 + '"]'), limit=50))
        with self.assertRaises(ValueError):
            bounded_read(io.StringIO("a" * 21), limit=20)
        with self.assertRaises(ValueError):
            list(bounded_lines(io.StringIO("a" * 21 + "\n"), limit=20))

    def test_batches_preserve_records(self):
        items = [("aaaa", "story"), ("bbb", "story"), ("cccccccccc", "article"), ("d", "story")]
        batches = list(bounded_batches(items, max_records=3, max_chars=6))
        self.assertEqual([item for batch in batches for item in batch], items)
        self.assertEqual([len(b) for b in batches], [1, 1, 1, 1])
        with self.assertRaises(ValueError):
            list(bounded_batches(items, record_limit=5))

    def test_exact_disk_index(self):
        digest = hashlib.sha256(b"sample").digest()
        with ExactDuplicateIndex() as index:
            path = Path(index.temp.name)
            self.assertIsNone(index.lookup(digest))
            index.add(digest, "train")
            self.assertEqual(index.lookup(digest), "train")
            self.assertTrue((path / "index.sqlite").exists())
        self.assertFalse(path.exists())

    def test_many_records_and_rollback(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "source.json"
            records = [f"Registro {i}" for i in range(1000)]
            source.write_text(json.dumps(records + records), encoding="utf-8")
            out = root / "out.jsonl"
            report = prepare(source, out)
            self.assertEqual(report["accepted"], 1000)
            self.assertEqual(report["duplicates"], 1000)
            self.assertEqual([json.loads(line)["text"] for line in out.read_text(encoding="utf-8").splitlines()], records)
            source.write_text(json.dumps(records) + " extra", encoding="utf-8")
            invalid = root / "invalid.jsonl"
            with self.assertRaises(ValueError):
                prepare(source, invalid)
            self.assertFalse(invalid.exists())

    def test_whatsapp_file_streaming(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "chat.txt"
            source.write_text("[5/1/26, 3:46:23 PM] A: Olá!\nTudo bem?\n[5/1/26, 3:47:23 PM] B: Sim.", encoding="utf-8")
            out = root / "out.jsonl"
            prepare(source, out, whatsapp=True)
            self.assertEqual([json.loads(line)["text"] for line in out.read_text(encoding="utf-8").splitlines()], ["Olá!\nTudo bem?", "Sim."])
