"""Biblioteca de textos locais; um registro independente por arquivo."""
import json
import os
import hashlib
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


def save_text(folder, *, title, category, origin="", text, cleaned_records=None, document_id=None, expected_revision=None):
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
    path = folder / f"{uuid4().hex}.ptgtp.json" if document_id is None else _document_path(folder, document_id)
    if document_id is not None:
        _check_revision(path, expected_revision)
    temporary = path if document_id is None else folder / f".{uuid4().hex}.tmp"
    stream = temporary.open("x", encoding="utf-8")
    try:
        with stream:
            json.dump(record, stream, ensure_ascii=False, indent=2)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise
    if document_id is not None:
        try:
            _check_revision(path, expected_revision)
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)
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
            result.append({"id": path.name, "title": str(value["title"]), "category": str(value["category"]),
                           "words": len(text.split()), "cleaned": isinstance(cleaned, list)})
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return result



def _document_path(folder, document_id):
    if not folder or not isinstance(document_id, str):
        raise ValueError("Documento inválido")
    if not document_id.endswith(".ptgtp.json") or Path(document_id).name != document_id:
        raise ValueError("Documento inválido")
    root = Path(folder)
    path = root / document_id
    if root.is_symlink() or path.is_symlink() or not path.is_file():
        raise ValueError("Documento não encontrado")
    return path


def _read(path):
    raw = path.read_bytes()
    value = json.loads(raw)
    if not is_library_record(value):
        raise ValueError("Arquivo não pertence à biblioteca")
    if not all(isinstance(value.get(k), str) for k in ("title", "category", "origin", "text")):
        raise ValueError("Registro inválido")
    if value["category"] not in CATEGORIES:
        raise ValueError("Categoria inválida")
    return value, hashlib.sha256(raw).hexdigest()


def _check_revision(path, expected_revision):
    _, revision = _read(path)
    if revision != expected_revision:
        raise ValueError("Documento alterado externamente; abra novamente antes de salvar")


def open_text(folder, document_id):
    value, revision = _read(_document_path(folder, document_id))
    return {**value, "revision": revision}


def delete_text(folder, document_id, expected_revision):
    path = _document_path(folder, document_id)
    _check_revision(path, expected_revision)
    path.unlink()
