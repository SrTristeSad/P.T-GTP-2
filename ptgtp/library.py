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


def save_text(folder, *, title, category, origin="", text, cleaned_records=None):
    if not folder:
        raise ValueError("Escolha uma pasta de entrada")
    folder = Path(folder)
    if not folder.is_dir() or folder.is_symlink():
        raise ValueError("Selecione uma pasta de entrada válida")
    if not title.strip() or not text.strip():
        raise ValueError("Informe título e conteúdo")
    if category not in CATEGORIES:
        raise ValueError("Categoria inválida")
    record = {"schema": SCHEMA, "title": title.strip(), "category": category,
              "origin": origin.strip(), "text": text}
    if cleaned_records is not None:
        if not isinstance(cleaned_records, list) or not cleaned_records or not all(isinstance(x, str) and x.strip() for x in cleaned_records):
            raise ValueError("Nenhum texto limpo válido")
        record["cleaned_records"] = cleaned_records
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


def list_texts(folder):
    """Lista somente registros da biblioteca; ignora arquivos externos."""
    if not folder or not Path(folder).is_dir():
        return []
    result = []
    for path in sorted(Path(folder).glob("*.ptgtp.json")):
        if path.is_symlink():
            continue
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
            if not is_library_record(value):
                continue
            cleaned = value.get("cleaned_records")
            text = "\n".join(cleaned) if isinstance(cleaned, list) else value["text"]
            result.append({"title": str(value["title"]), "category": str(value["category"]),
                           "words": len(text.split()), "cleaned": isinstance(cleaned, list)})
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return result
