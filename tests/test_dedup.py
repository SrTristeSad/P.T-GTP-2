import json
import tempfile
import unittest
from pathlib import Path
from ptgtp.core import prepare
from ptgtp.dedup import NearDuplicateIndex

TEXT = ("Durante a manhã a equipe percorreu o caminho ao lado do rio para observar "
        "as mudanças na vegetação e registrar informações sobre a umidade do solo. "
        "Depois os pesquisadores organizaram seus apontamentos e compararam os dados "
        "com registros anteriores de diferentes regiões do país.")
VARIANT = TEXT.replace("apontamentos", "relatórios")


class NearDuplicateTests(unittest.TestCase):
    def test_variations_and_guards(self):
        with NearDuplicateIndex() as index:
            self.assertIsNone(index.check(TEXT))
            self.assertEqual(index.check(VARIANT, "validation"), "train")
            self.assertEqual(index.check(TEXT.upper().replace(".", "!")), "train")
            self.assertIsNone(index.check(TEXT.replace("registrar", "não registrar")))
            self.assertIsNone(index.check(TEXT + " A amostra tinha 20 unidades."))
            self.assertIsNone(index.check(TEXT + " A amostra tinha 30 unidades."))
            self.assertIsNone(index.check("Olá, tudo bem?"))
            self.assertIsNone(index.check("Olá, tudo bem!"))
            temp_path = Path(index.temp.name)
        self.assertFalse(temp_path.exists())

    def test_cross_split_and_opt_out(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "input"
            source.mkdir()
            (source / "a.json").write_text(json.dumps([TEXT, "Registro exclusivo A"]), encoding="utf-8")
            (source / "b.json").write_text(json.dumps([VARIANT, "Registro exclusivo B"]), encoding="utf-8")
            train, valid = root / "train.jsonl", root / "valid.jsonl"
            report = prepare(source, train, validation_output=valid, near_duplicates=True)
            self.assertEqual(report["near_duplicates"], 1)
            self.assertEqual(report["cross_split_duplicates"], 1)
            self.assertEqual(report["split"]["train"], 2)
            self.assertEqual(report["split"]["validation"], 1)
            report = prepare(source, root / "all.jsonl", near_duplicates=False)
            self.assertEqual(report["accepted"], 4)

    def test_exact_duplicate_counter_unchanged(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "input.json"
            source.write_text(json.dumps([TEXT, TEXT, VARIANT]), encoding="utf-8")
            report = prepare(source, root / "out.jsonl", near_duplicates=True)
            self.assertEqual(report["duplicates"], 1)
            self.assertEqual(report["near_duplicates"], 1)
            self.assertEqual(report["accepted"], 1)

    def test_invalid_threshold(self):
        with self.assertRaises(ValueError):
            NearDuplicateIndex(0.5)
