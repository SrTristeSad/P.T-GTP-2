import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from ptgtp.core import normalize, prepare, redact, whatsapp_messages


class CoreTests(unittest.TestCase):
    def test_preserve_language(self):
        self.assertEqual(normalize("Eu não quero perder você! \r\n\nOlá!"), "Eu não quero perder você!\n\nOlá!")

    def test_privacy(self):
        text, counts = redact("Email: teste@example.com; CPF 123.456.789-00; telefone (71) 99999-9999.")
        self.assertNotIn("teste@example.com", text)
        self.assertEqual(counts, {"EMAIL": 1, "CPF": 1, "PHONE": 1})

    def test_whatsapp(self):
        raw = "[5/1/26, 3:46:23 PM] Ana: Olá!\nTudo bem?\n06/01/2026 15:30 - B: Sim."
        self.assertEqual(list(whatsapp_messages(raw)), ["Olá!\nTudo bem?", "Sim."])

    def test_dataset(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            source = root / "input"
            source.mkdir()
            (source / "a.txt").write_text("Olá!", encoding="utf-8")
            (source / "b.json").write_text('[{"text":"Olá!"},{"text":"Adeus."}]', encoding="utf-8")
            output = root / "data.jsonl"
            report = prepare(source, output)
            self.assertEqual(report["accepted"], 2)
            self.assertEqual(report["duplicates"], 1)
            self.assertEqual([json.loads(line)["text"] for line in output.read_text(encoding="utf-8").splitlines()], ["Olá!", "Adeus."])
            with self.assertRaises(FileExistsError):
                prepare(source, output)
            with self.assertRaises(ValueError):
                prepare(source, source / "data.jsonl")

    def test_invalid_input_removes_partial_output(self):
        with tempfile.TemporaryDirectory() as root:
            source = Path(root) / "bad.jsonl"
            output = Path(root) / "data.jsonl"
            source.write_text('{"text":"Olá"}\nINVALID', encoding="utf-8")
            with self.assertRaises(ValueError):
                prepare(source, output)
            self.assertFalse(output.exists())


    def test_empty_dataset_rolls_back_all_outputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source, output, quality = root / "empty.txt", root / "train.jsonl", root / "quality.jsonl"
            source.write_text("   \n\t", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Nenhum registro útil"):
                prepare(source, output, quality_report=quality, quality_neural=False)
            self.assertFalse(output.exists())
            self.assertFalse(quality.exists())
            self.assertTrue(source.exists())

    def test_final_progress_failure_rolls_back(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source, output, quality = root / "a.txt", root / "train.jsonl", root / "quality.jsonl"
            source.write_text("Texto válido.", encoding="utf-8")

            def progress(done, total):
                if done == total:
                    raise RuntimeError("Falha na notificação final")

            with self.assertRaises(RuntimeError):
                prepare(source, output, quality_report=quality, quality_neural=False, progress=progress)
            self.assertFalse(output.exists())
            self.assertFalse(quality.exists())
            self.assertTrue(source.exists())

    def test_quality_uses_selected_device(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source, output, quality = root / "a.txt", root / "train.jsonl", root / "quality.jsonl"
            source.write_text("Texto válido.", encoding="utf-8")
            with patch("ptgtp.core.resolve_device"), patch("ptgtp.core.assess", return_value={
                "words": 2, "characters": 13, "flags": []
            }) as assessor:
                report = prepare(source, output, quality_report=quality, quality_neural=True, device="cuda:0")
            self.assertEqual(assessor.call_args.kwargs["device"], "cuda:0")
            self.assertEqual(report["neural_device"], "cuda:0")


if __name__ == "__main__":
    unittest.main()
