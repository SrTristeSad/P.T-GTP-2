"""Registro de tokenizers locais, separado das fontes de treinamento."""
import hashlib
import os
import re
from pathlib import Path
from uuid import uuid4

from .tokenization import LocalTokenizer

TOKENIZER_LIMIT = 32 * 1024 * 1024
TOKENIZER_ID = re.compile(r"[a-f0-9]{64}")


class TokenizerRegistry:
    def __init__(self, root):
        self.folder = Path(root) / "tokenizers"
        if self.folder.is_symlink():
            raise ValueError("Diretório de tokenizers inválido")
        self.folder.mkdir(mode=0o700, exist_ok=True)

    def path(self, identifier):
        if not isinstance(identifier, str) or not TOKENIZER_ID.fullmatch(identifier):
            raise ValueError("Identificador de tokenizer inválido")
        path = self.folder / (identifier + ".json")
        if path.is_symlink() or not path.is_file():
            raise ValueError("Tokenizer não encontrado")
        return path

    def register(self, raw):
        if not raw or len(raw) > TOKENIZER_LIMIT:
            raise ValueError("Tokenizer vazio ou acima de 32 MiB")
        identifier = hashlib.sha256(raw).hexdigest()
        target = self.folder / (identifier + ".json")
        temporary = self.folder / ("." + uuid4().hex + ".json")
        try:
            with temporary.open("xb") as stream:
                stream.write(raw)
            LocalTokenizer(temporary)
            try:
                os.link(temporary, target)
            except FileExistsError:
                if self.path(identifier).read_bytes() != raw:
                    raise ValueError("Tokenizer armazenado não corresponde ao identificador")
            return identifier
        finally:
            temporary.unlink(missing_ok=True)

    def list(self):
        return [{"id": p.stem, "bytes": p.stat().st_size}
                for p in sorted(self.folder.glob("*.json"))
                if TOKENIZER_ID.fullmatch(p.stem) and p.is_file() and not p.is_symlink()]

    def verified_path(self, identifier):
        path = self.path(identifier)
        if path.stat().st_size > TOKENIZER_LIMIT:
            raise ValueError("Tokenizer excede o limite")
        with path.open("rb") as stream:
            digest = hashlib.sha256(stream.read(TOKENIZER_LIMIT + 1)).hexdigest()
        if digest != identifier:
            raise ValueError("Tokenizer alterado após registro")
        return path
