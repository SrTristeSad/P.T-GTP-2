import json
import tempfile
import unittest
from pathlib import Path
from ptgtp.library import save_text, list_texts, open_text, delete_text
from ptgtp.core import prepare, clean_library_text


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


    def test_cleaned_library_whatsapp_not_parsed_twice(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / "entrada"
            folder.mkdir()
            original = "[5/1/26, 3:46:23 PM] Ana: Meu email é teste@example.com"
            records, counts = clean_library_text(original, "whatsapp")
            self.assertEqual(records, ["Meu email é [EMAIL]"])
            self.assertEqual(counts, {"EMAIL": 1})
            path = save_text(folder, title="Conversa", category="whatsapp",
                             text=original, cleaned_records=records)
            self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["text"], original)
            self.assertTrue(list_texts(folder)[0]["cleaned"])
            out = root / "treino.jsonl"
            prepare(folder, out)
            self.assertEqual(json.loads(out.read_text(encoding="utf-8"))["text"], records[0])

    def test_no_implicit_folder(self):
        with self.assertRaises(ValueError):
            save_text("", title="Título", category="story", text="Texto")


    def test_edit_and_delete_library_document(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = save_text(tmp, title="Primeiro", category="story", text="A")
            original = open_text(tmp, p.name)
            same = save_text(tmp, title="Revisado", category="story", text="B",
                             cleaned_records=["B"], document_id=p.name,
                             expected_revision=original["revision"])
            self.assertEqual(same, p)
            self.assertEqual(len(list_texts(tmp)), 1)
            current = open_text(tmp, p.name)
            self.assertEqual(current["title"], "Revisado")
            with self.assertRaises(ValueError):
                delete_text(tmp, p.name, original["revision"])
            with self.assertRaises(ValueError):
                save_text(tmp, title="Inválido", category="story", text="C",
                          document_id=p.name, expected_revision=original["revision"])
            self.assertEqual(open_text(tmp, p.name)["text"], "B")
            delete_text(tmp, p.name, current["revision"])
            self.assertFalse(p.exists())

    def test_cannot_delete_external_json_or_traverse(self):
        with tempfile.TemporaryDirectory() as tmp:
            external = Path(tmp) / "external.ptgtp.json"
            external.write_text('{"text":"original"}', encoding="utf-8")
            with self.assertRaises(ValueError):
                delete_text(tmp, external.name, "invalid")
            with self.assertRaises(ValueError):
                open_text(tmp, "../external.ptgtp.json")
            self.assertTrue(external.exists())
