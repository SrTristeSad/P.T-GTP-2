import json
import tempfile
import unittest
from pathlib import Path
from ptgtp.privacy import redact, has_unresolved_context
from ptgtp.core import prepare, clean_library_text
from ptgtp.quality import assess


class PrivacyTests(unittest.TestCase):
    def test_contextual_fields(self):
        raw = ("Nome completo: Ana Maria da Silva; Meu endereço: Rua das Flores, 123; "
               "RG: 12.345.678-9; CEP: 12345-678; Data de nascimento: 01/02/1990.")
        text, counts = redact(raw)
        self.assertEqual(text, "Nome completo: [NAME]; Meu endereço: [ADDRESS]; RG: [RG]; CEP: [CEP]; Data de nascimento: [BIRTH_DATE].")
        self.assertEqual(counts, {"NAME": 1, "ADDRESS": 1, "RG": 1, "CEP": 1, "BIRTH_DATE": 1})
        self.assertEqual(redact(text), (text, {}))

    def test_credential_span_preserves_rest(self):
        text, counts = redact("Minha senha: exemplo-secreto, mas não conte a ninguém.")
        self.assertEqual(text, "Minha senha: [DADO_PRIVADO], mas não conte a ninguém.")
        self.assertEqual(counts, {"DADO_PRIVADO": 1})
        self.assertEqual(redact('Meu token: "exemplo de token"; fim.')[0], "Meu token: [DADO_PRIVADO]; fim.")

    def test_narrative_and_ordinary_date_preserved(self):
        text = "Ana Maria da Silva encontrou João em 01/02/1990. O número do capítulo era 12345."
        self.assertEqual(redact(text), (text, {}))

    def test_identifiers_and_url(self):
        text, counts = redact("CPF: 52998224725; cartão de crédito: 4111 1111 1111 1111; https://example.com/?cpf=52998224725.")
        self.assertEqual(text, "CPF: [CPF]; cartão de crédito: [CARD]; [URL].")
        self.assertEqual(counts, {"CPF": 1, "CARD": 1, "URL": 1})

    def test_unresolved_context(self):
        self.assertTrue(has_unresolved_context("Meu endereço é perto da praça."))
        self.assertTrue(has_unresolved_context("Meu CPF: [CPF], meu endereço fica perto."))
        self.assertFalse(has_unresolved_context("Meu CPF: [CPF]; meu endereço: [ADDRESS]"))
        self.assertIn("contexto_privado_nao_resolvido", assess("Meu endereço fica perto.", neural=False)["flags"])

    def test_library_and_export_consistent(self):
        raw = "Minha senha: segredo; continue a leitura."
        cleaned, _ = clean_library_text(raw, "dialogue", neural=False)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "a.txt"
            source.write_text(raw, encoding="utf-8")
            out = root / "out.jsonl"
            report = prepare(source, out)
            self.assertEqual(json.loads(out.read_text(encoding="utf-8"))["text"], cleaned[0])
            self.assertEqual(report["redactions"], {"DADO_PRIVADO": 1})
            out = root / "unmasked.jsonl"
            prepare(source, out, privacy=False)
            self.assertEqual(json.loads(out.read_text(encoding="utf-8"))["text"], raw)
