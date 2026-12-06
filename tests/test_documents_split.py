import json
import tempfile
import unittest
from pathlib import Path
from ptgtp.core import prepare, normalize
from ptgtp.documents import extract_html


class DocumentTests(unittest.TestCase):
    def test_html(self):
        self.assertEqual(normalize(extract_html("<head><title>Hidden</title></head><p>Olá &amp; tchau!</p><script>bad()</script><p>Sim.</p>")), "Olá & tchau!\n\nSim.")

    def test_emoji(self):
        self.assertEqual(normalize("👩‍💻"), "👩‍💻")

    def test_docx(self):
        try:
            from docx import Document
        except ImportError:
            self.skipTest("extra documents ausente")
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "sample.docx"
            doc = Document()
            doc.add_paragraph("Olá!")
            table = doc.add_table(rows=1, cols=2)
            table.cell(0, 0).text = "A"
            table.cell(0, 1).text = "B"
            doc.save(source)
            output = root / "data.jsonl"
            prepare(source, output)
            self.assertEqual(json.loads(output.read_text(encoding="utf-8"))["text"], "Olá!\n\nA B")

    def test_pdf_without_text(self):
        try:
            from pypdf import PdfWriter
        except ImportError:
            self.skipTest("extra documents ausente")
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "blank.pdf"
            writer = PdfWriter()
            writer.add_blank_page(width=100, height=100)
            with source.open("wb") as f:
                writer.write(f)
            output = root / "data.jsonl"
            with self.assertRaises(ValueError):
                prepare(source, output)
            self.assertFalse(output.exists())


class SplitTests(unittest.TestCase):
    def test_grouping_and_deduplication(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "input"
            source.mkdir()
            for i in range(4):
                (source / f"{i}.json").write_text(json.dumps(["repetido", f"texto {i}", f"outro {i}"]), encoding="utf-8")
            train, valid = root / "train.jsonl", root / "valid.jsonl"
            report = prepare(source, train, validation_output=valid, validation_fraction=0.25)
            def records(path):
                return {json.loads(line)["text"] for line in path.read_text(encoding="utf-8").splitlines()}
            a, b = records(train), records(valid)
            self.assertFalse(a & b)
            self.assertEqual(report["duplicates"], 3)
            self.assertEqual(report["split"]["validation_files"], 1)
            for i in range(4):
                self.assertEqual(f"texto {i}" in a, f"outro {i}" in a)
            second_train, second_valid = root / "train2.jsonl", root / "valid2.jsonl"
            prepare(source, second_train, validation_output=second_valid, validation_fraction=0.25)
            self.assertEqual(train.read_bytes(), second_train.read_bytes())
            self.assertEqual(valid.read_bytes(), second_valid.read_bytes())

    def test_existing_validation_preserved(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "input"
            source.mkdir()
            for i in range(2):
                (source / f"{i}.txt").write_text(str(i), encoding="utf-8")
            train, valid = root / "train.jsonl", root / "valid.jsonl"
            valid.write_text("preservar", encoding="utf-8")
            with self.assertRaises(FileExistsError):
                prepare(source, train, validation_output=valid)
            self.assertFalse(train.exists())
            self.assertEqual(valid.read_text(encoding="utf-8"), "preservar")
