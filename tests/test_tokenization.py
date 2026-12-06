import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from ptgtp.core import prepare
from ptgtp.tokenization import export_rows


class FakeTokenizer:
    sha256 = "test"
    def encode(self, text):
        return list(range(len(text.split())))


class TokenizationTests(unittest.TestCase):
    def test_chunks_preserve_all_ids(self):
        rows = list(export_rows("a b c d e f g", "tokens", FakeTokenizer(), 3))
        self.assertEqual([i for row in rows for i in row["input_ids"]], list(range(7)))
        self.assertTrue(all(len(row["input_ids"]) <= 3 for row in rows))
        self.assertTrue(all(row["attention_mask"] == [1] * len(row["input_ids"]) for row in rows))

    def test_text_default_unchanged(self):
        self.assertEqual(list(export_rows("Olá!", "text")), [{"text": "Olá!"}])

    def test_token_export_and_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "input"
            source.mkdir()
            (source / "a.txt").write_text("a b c d e f g", encoding="utf-8")
            tokenizer = source / "tokenizer.json"
            tokenizer.write_text("{}", encoding="utf-8")
            out = root / "out.jsonl"
            with patch("ptgtp.core.LocalTokenizer", return_value=FakeTokenizer()):
                report = prepare(source, out, profile="tokens", tokenizer_path=tokenizer, max_tokens=3)
            rows = [json.loads(line) for line in out.read_text(encoding="utf-8").splitlines()]
            self.assertEqual([i for row in rows for i in row["input_ids"]], list(range(7)))
            self.assertEqual(report["accepted"], 1)
            self.assertEqual(report["output_rows"]["train"], 3)
            self.assertEqual(report["tokens"]["train"], 7)
            self.assertEqual(report["files"], 1)
            manifest = json.loads((root / "out.manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["tokenizer_sha256"], "test")
            self.assertFalse(manifest["special_tokens"])
            self.assertEqual(manifest["max_tokens"], 3)

    def test_quality_row_range(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "a.txt"
            source.write_text("teste " * 40, encoding="utf-8")
            out, quality = root / "out.jsonl", root / "quality.jsonl"
            with patch("ptgtp.core.LocalTokenizer", return_value=FakeTokenizer()):
                prepare(source, out, profile="tokens", tokenizer_path=root / "tokenizer.json",
                        max_tokens=10, quality_report=quality, quality_neural=False)
            entries = [json.loads(line) for line in quality.read_text(encoding="utf-8").splitlines()]
            self.assertEqual((entries[0]["row"], entries[0]["row_end"]), (1, 4))

    def test_existing_manifest_rollback(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source, out = root / "a.txt", root / "out.jsonl"
            source.write_text("Olá!", encoding="utf-8")
            manifest = root / "out.manifest.json"
            manifest.write_text("original", encoding="utf-8")
            with patch("ptgtp.core.LocalTokenizer", return_value=FakeTokenizer()):
                with self.assertRaises(FileExistsError):
                    prepare(source, out, profile="tokens", tokenizer_path=root / "tokenizer.json")
            self.assertFalse(out.exists())
            self.assertEqual(manifest.read_text(encoding="utf-8"), "original")

    def test_real_local_tokenizer(self):
        try:
            from tokenizers import Tokenizer
            from tokenizers.models import WordLevel
            from tokenizers.pre_tokenizers import Whitespace
        except ImportError:
            self.skipTest("Instale o extra tokenization")
        from ptgtp.tokenization import LocalTokenizer
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "tokenizer.json"
            tok = Tokenizer(WordLevel({"[UNK]": 0, "Olá": 1, "mundo": 2}, unk_token="[UNK]"))
            tok.pre_tokenizer = Whitespace()
            tok.enable_truncation(max_length=2)
            tok.enable_padding(length=5)
            tok.save(str(path))
            local = LocalTokenizer(path)
            self.assertEqual(local.encode("Olá mundo Olá"), [1, 2, 1])
            self.assertEqual(local.sha256, hashlib.sha256(path.read_bytes()).hexdigest())
