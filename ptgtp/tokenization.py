"""Perfis de saída e tokenização local, sem executar código de modelos remotos."""
import hashlib
from pathlib import Path

PROFILES = {
    "text": "JSONL de texto (universal)",
    "tokens": "JSONL tokenizado (input_ids)",
}


class LocalTokenizer:
    def __init__(self, path):
        if not path:
            raise ValueError("Escolha um tokenizer.json local")
        path = Path(path)
        if not path.is_file() or path.suffix.lower() != ".json":
            raise ValueError("Escolha um arquivo tokenizer.json válido")
        try:
            from tokenizers import Tokenizer
        except (ImportError, OSError) as exc:
            raise ValueError("Instale o extra tokenization") from exc
        raw = path.read_bytes()
        self.sha256 = hashlib.sha256(raw).hexdigest()
        try:
            self.tokenizer = Tokenizer.from_str(raw.decode("utf-8"))
            # Não aplicar truncamento nem padding definidos pelo arquivo.
            self.tokenizer.no_truncation()
            self.tokenizer.no_padding()
        except Exception as exc:
            raise ValueError("Tokenizer JSON incompatível") from exc

    def encode(self, text):
        try:
            return self.tokenizer.encode(text, add_special_tokens=False).ids
        except Exception as exc:
            raise ValueError("Falha ao tokenizar texto") from exc


def export_rows(text, profile, tokenizer=None, max_tokens=2048):
    """Mantém todos os tokens, sem padding, truncamento ou tokens especiais."""
    if profile == "text":
        yield {"text": text}
        return
    if profile != "tokens" or tokenizer is None:
        raise ValueError("Perfil ou tokenizer inválido")
    if not 2 <= max_tokens <= 131072:
        raise ValueError("Limite de tokens inválido")
    ids = tokenizer.encode(text)
    if not ids:
        raise ValueError("Tokenizer produziu zero tokens para um registro")
    # Evita uma sequência de um único token no final quando possível.
    start = 0
    while start < len(ids):
        end = min(start + max_tokens, len(ids))
        if len(ids) - end == 1 and end - start > 2:
            end -= 1
        chunk = ids[start:end]
        yield {"input_ids": chunk, "attention_mask": [1] * len(chunk)}
        start = end
