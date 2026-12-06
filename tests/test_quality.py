import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from ptgtp.core import prepare, ProcessingCancelled
from ptgtp.quality import assess, new_summary, accumulate


class QualityTests(unittest.TestCase):
    def test_short_dialogue_not_penalized(self):
        for text in ("Sim.", "Não!", "Oi, tudo bem?", "Olá 😊"):
            self.assertEqual(assess(text, neural=False)["flags"], [])

    def test_objective_indicators(self):
        self.assertIn("possivel_codificacao_danificada", assess("Ol\ufffd mundo", neural=False)["flags"])
        self.assertIn("repeticao_excessiva", assess("teste " * 40, neural=False)["flags"])
        self.assertIn("sem_conteudo_alfanumerico", assess("[EMAIL] [CPF]", neural=False)["flags"])
        self.assertIn("muitos_simbolos", assess("!" * 60, neural=False)["flags"])

    def test_neural_is_advisory(self):
        with patch("ptgtp.quality.discard_reasons", return_value=iter(["ruido_neural", "privacidade_neural"])):
            result = assess("Exemplo de texto.\nOutro exemplo.")
        self.assertEqual(result["flags"], ["possivel_dado_privado_neural", "possivel_ruido_neural"])
        summary = new_summary()
        accumulate(summary, result)
        self.assertEqual(summary["flagged"], 1)
        self.assertEqual(summary["reviewed"], 1)

    def test_export_sidecar_does_not_filter_or_leak_text(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "source.json"
            texts = ["Olá!", "Texto \ufffd privado", "teste " * 40]
            source.write_text(json.dumps(texts), encoding="utf-8")
            out, quality = root / "out.jsonl", root / "quality.jsonl"
            report = prepare(source, out, quality_report=quality, quality_neural=False)
            exported = [json.loads(line)["text"] for line in out.read_text(encoding="utf-8").splitlines()]
            self.assertEqual(exported, [t.strip() for t in texts])
            entries = [json.loads(line) for line in quality.read_text(encoding="utf-8").splitlines()]
            self.assertEqual([entry["row"] for entry in entries[:-1]], [2, 3])
            self.assertEqual(entries[-1]["type"], "summary")
            self.assertEqual(report["quality"]["flagged"], 2)
            self.assertEqual(report["quality"]["reviewed"], 3)
            self.assertNotIn("privado", quality.read_text(encoding="utf-8"))
            self.assertTrue(all("text" not in entry for entry in entries))

    def test_existing_report_preserved_and_partial_output_removed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source, out, quality = root / "a.txt", root / "out.jsonl", root / "quality.jsonl"
            source.write_text("Olá!", encoding="utf-8")
            quality.write_text("preservar", encoding="utf-8")
            with self.assertRaises(FileExistsError):
                prepare(source, out, quality_report=quality)
            self.assertFalse(out.exists())
            self.assertEqual(quality.read_text(encoding="utf-8"), "preservar")

    def test_cancel_removes_report_and_dataset(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source, out, quality = root / "a.txt", root / "out.jsonl", root / "quality.jsonl"
            source.write_text("Olá!", encoding="utf-8")
            with patch("ptgtp.core.assess", side_effect=ProcessingCancelled):
                with self.assertRaises(ProcessingCancelled):
                    prepare(source, out, quality_report=quality)
            self.assertFalse(out.exists())
            self.assertFalse(quality.exists())
            self.assertTrue(source.exists())
