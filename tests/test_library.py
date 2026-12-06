import json
import tempfile
import unittest
from pathlib import Path
from ptgtp.library import save_text
from ptgtp.core import prepare


class LibraryTests(unittest.TestCase):
    def test_library_and_mixed_inputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / "entrada"
            folder.mkdir()
            first = save_text(folder, title="Título privado", category="story",
                              origin="Origem privada", text="Era uma vez!")
            second = save_text(folder, title="Conversa", category="whatsapp",
                               text="[5/1/26, 3:46:23 PM] Ana: Olá!\n[5/1/26, 3:47:23 PM] B: <mídia oculta>")
            self.assertNotEqual(first, second)
            external = root / "externo.csv"
            external.write_text("mensagem\nOutro texto\n", encoding="utf-8")
            out = root / "treino.jsonl"
            report = prepare([folder, external], out, field="mensagem")
            records = [json.loads(line) for line in out.read_text(encoding="utf-8").splitlines()]
            self.assertEqual(report["accepted"], 3)
            self.assertEqual({r["text"] for r in records}, {"Era uma vez!", "Olá!", "Outro texto"})
            self.assertTrue(all(set(r) == {"text"} for r in records))
            self.assertEqual(json.loads(first.read_text(encoding="utf-8"))["origin"], "Origem privada")

    def test_reject_empty_text(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                save_text(tmp, title="Título", category="story", text=" ")
            self.assertEqual(list(Path(tmp).iterdir()), [])

    def test_invalid_whatsapp_does_not_silently_discard(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / "entrada"
            folder.mkdir()
            save_text(folder, title="Conversa", category="whatsapp", text="texto sem cabeçalho")
            out = root / "treino.jsonl"
            with self.assertRaises(ValueError):
                prepare(folder, out)
            self.assertFalse(out.exists())
