"""Biblioteca web: limpeza convencional limitada, revisões e metadados."""
from threading import BoundedSemaphore

from .core import clean_library_text
from .library import open_text, save_text, delete_text

MAX_TEXT_BYTES = 2 * 1024 * 1024
MAX_LIBRARY_BYTES = 16 * 1024 * 1024
PAGE_SIZE = 50


class PreviewBusy(ValueError):
    pass


_preview_slot = BoundedSemaphore(1)


def validate_text(text):
    if not isinstance(text, str) or not text.strip() or len(text.encode("utf-8")) > MAX_TEXT_BYTES:
        raise ValueError("Texto vazio ou acima de 2 MiB em UTF-8")


def preview_text(text, category):
    """Prévia determinística, sem carregar um segundo PyTorch na API."""
    validate_text(text)
    if not _preview_slot.acquire(blocking=False):
        raise PreviewBusy("Outra prévia está em processamento")
    try:
        records, counts = clean_library_text(text, category, neural=False)
        if sum(len(value.encode("utf-8")) for value in records) > MAX_TEXT_BYTES:
            raise ValueError("Resultado limpo acima de 2 MiB")
        return {"records": records, "counts": counts}
    finally:
        _preview_slot.release()


def read_document(store, relative):
    path = store.input_path(relative)
    return read_library_path(path)


def read_library_path(path):
    if not path.name.endswith(".ptgtp.json") or path.stat().st_size > MAX_LIBRARY_BYTES:
        raise ValueError("Registro inválido ou acima de 16 MiB")
    value = open_text(path.parent, path.name)
    validate_text(value["text"])
    return value


def page_documents(store, folder, offset=0):
    root = store.input_path(folder, directory=True)
    paths = sorted(p for p in root.glob("*.ptgtp.json") if p.is_file() and not p.is_symlink()
                   and not p.name.startswith("."))
    items = []
    for path in paths[offset:offset + PAGE_SIZE]:
        relative = path.relative_to(store.inputs).as_posix()
        try:
            value = read_library_path(path)
            items.append({"path": relative, "title": value["title"], "category": value["category"],
                          "cleaned": isinstance(value.get("cleaned_records"), list),
                          "words": len(value["text"].split()), "valid": True})
        except (OSError, ValueError, TypeError, KeyError):
            items.append({"path": relative, "title": path.name, "valid": False})
    return {"items": items, "offset": offset, "total": len(paths), "page_size": PAGE_SIZE}


def update_document(store, relative, revision, *, title, category, origin, text, clean):
    validate_text(text)
    cleaned = preview_text(text, category)["records"] if clean else None
    with store.editable_source(relative) as path:
        read_library_path(path)
        save_text(path.parent, title=title, category=category, origin=origin, text=text,
                  cleaned_records=cleaned, document_id=path.name, expected_revision=revision)
        return read_library_path(path)["revision"]


def remove_document(store, relative, revision):
    with store.editable_source(relative) as path:
        read_library_path(path)
        delete_text(path.parent, path.name, revision)
