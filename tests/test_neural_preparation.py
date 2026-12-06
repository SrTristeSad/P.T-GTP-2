import unittest
from unittest.mock import patch
from ptgtp.core import clean_library_text
from ptgtp.neural import load_model, predict, predict_many, torch_model
from ptgtp.cleanup import clean_content, clean_contents


class NeuralPreparationTests(unittest.TestCase):
    def test_model_available_and_probabilities(self):
        model = load_model()
        self.assertEqual(model["labels"], ["useful", "noise", "private"])
        probabilities = predict("A menina encontrou um livro.")
        self.assertAlmostEqual(sum(probabilities.values()), 1.0, places=6)
        self.assertTrue(all(0 <= value <= 1 for value in probabilities.values()))

    def test_document_noise_and_repeated_paragraph(self):
        paragraph = "Este parágrafo contém uma explicação longa que deve permanecer."
        source = "Publicidade\n\n" + paragraph + "\n\n" + paragraph
        records, counts = clean_library_text(source, "article", neural=False)
        self.assertEqual(records, [paragraph])
        self.assertEqual(counts["ruido_documental"], 1)
        self.assertEqual(counts["paragrafos_duplicados"], 1)

    def test_fiction_keeps_dialogue_and_repetition(self):
        text = "Continue lendo!\n\nEste é um refrão.\n\nEste é um refrão."
        records, _ = clean_library_text(text, "story", neural=False)
        self.assertEqual(records, [text])

    def test_neural_removes_only_document_noise(self):
        with patch("ptgtp.cleanup.discard_reasons", side_effect=lambda lines, **kw: ("ruido_neural" for _ in lines)):
            text, counts = clean_content("Clique aqui para receber ofertas especiais.", "article")
            self.assertEqual(text, "")
            self.assertEqual(counts["ruido_neural"], 1)
            text, counts = clean_content("Clique aqui para receber ofertas especiais.", "story")
            self.assertEqual(text, "Clique aqui para receber ofertas especiais.")
            self.assertNotIn("ruido_neural", counts)

    def test_neural_privacy_alert_does_not_delete(self):
        with patch("ptgtp.cleanup.discard_reasons", side_effect=lambda lines, **kw: ("privacidade_neural" for _ in lines)):
            text, counts = clean_content("Meu endereço mudou recentemente.", "dialogue")
            self.assertEqual(text, "Meu endereço mudou recentemente.")
            self.assertEqual(counts["alerta_privacidade_neural"], 1)

    def test_explicit_secret(self):
        records, counts = clean_library_text("Minha senha: exemplo-secreto\nOlá!", "dialogue", neural=False)
        self.assertEqual(records, ["Minha senha: [DADO_PRIVADO]\nOlá!"])
        self.assertEqual(counts["credenciais_ou_dados"], 1)

    def test_pytorch_batch(self):
        import torch
        model = torch_model()
        self.assertIsInstance(model, torch.nn.Module)
        self.assertEqual(next(model.parameters()).device.type, "cpu")
        self.assertEqual(sum(p.numel() for p in model.parameters()), 9315)
        self.assertFalse(model.training)
        texts = ["Olá, tudo bem?", "Inscreva-se na newsletter.", "Minha senha é um exemplo."]
        batch = list(predict_many(texts, batch_size=2))
        self.assertEqual(len(batch), len(texts))
        for text, result in zip(texts, batch):
            for label, probability in predict(text).items():
                self.assertAlmostEqual(result[label], probability, places=6)

    def test_multiple_records_batch_and_category(self):
        with patch("ptgtp.cleanup.discard_reasons", side_effect=lambda lines, **kw: ("ruido_neural" for _ in lines)) as classifier:
            result = list(clean_contents([("Anúncio de ofertas", "article"), ("Anúncio de ofertas", "story"), ("Já limpo", None)]))
            self.assertEqual(result[0][0], "")
            self.assertEqual(result[1][0], "Anúncio de ofertas")
            self.assertEqual(result[2], ("Já limpo", {}))
            self.assertEqual(classifier.call_count, 1)
