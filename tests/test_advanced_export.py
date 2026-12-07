import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ptgtp.core import prepare, ProcessingCancelled
from ptgtp.library import save_text


class AdvancedExportTests(unittest.TestCase):
    def test_folder_mixed_categories(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "input"
            source.mkdir()
            (source / "a.md").write_text("Publicidade\n\nTexto do artigo.", encoding="utf-8")
            save_text(source, title="Ficção", category="story", text="Publicidade\n\nFala do personagem.")
            save_text(source, title="Já limpo", category="article", text="Original", cleaned_records=["Publicidade\n\nTexto previamente revisado."])
            out = root / "out.jsonl"
            report = prepare(source, out, advanced=True, category="article", batch_size=8)
            values = {json.loads(line)["text"] for line in out.read_text(encoding="utf-8").splitlines()}
            self.assertEqual(values, {"Texto do artigo.", "Publicidade\n\nFala do personagem.", "Publicidade\n\nTexto previamente revisado."})
            self.assertEqual(report["cleanup"]["ruido_documental"], 1)

    def test_privacy_disabled_does_not_mask_external_text(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "text.txt"
            source.write_text("Minha senha: exemplo", encoding="utf-8")
            out = root / "out.jsonl"
            prepare(source, out, advanced=True, privacy=False, category="story")
            self.assertEqual(json.loads(out.read_text(encoding="utf-8"))["text"], "Minha senha: exemplo")

    def test_batch_cancel_removes_output(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "text.txt"
            source.write_text("Primeira linha\nSegunda linha", encoding="utf-8")
            out = root / "out.jsonl"
            with patch("ptgtp.cleanup.discard_reasons", side_effect=ProcessingCancelled):
                with self.assertRaises(ProcessingCancelled):
                    prepare(source, out, advanced=True)
            self.assertFalse(out.exists())
            self.assertTrue(source.exists())
