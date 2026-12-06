"""Biblioteca de textos locais; um registro independente por arquivo."""
import json
from pathlib import Path
from uuid import uuid4

SCHEMA = "ptgtp.library.v1"
CATEGORIES = {
    "story": "História / ficção",
    "dialogue": "Diálogo",
    "whatsapp": "WhatsApp (exportação)",
    "article": "Artigo / notícia",
    "technical": "Documentação técnica",
    "educational": "Texto educativo",
    "qa": "Perguntas e respostas",
    "other": "Texto livre",
}


def save_text(folder, *, title, category, origin="", text):
    folder = Path(folder)
    if not folder.is_dir() or folder.is_symlink():
        raise ValueError("Selecione uma pasta de entrada válida")
    if not title.strip() or not text.strip():
        raise ValueError("Informe título e conteúdo")
    if category not in CATEGORIES:
        raise ValueError("Categoria inválida")
    record = {"schema": SCHEMA, "title": title.strip(), "category": category,
              "origin": origin.strip(), "text": text}
    path = folder / f"{uuid4().hex}.ptgtp.json"
    stream = path.open("x", encoding="utf-8")
    try:
        with stream:
            json.dump(record, stream, ensure_ascii=False, indent=2)
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return path


def is_library_record(value):
    return isinstance(value, dict) and value.get("schema") == SCHEMA
