"""Limpeza conservadora, importação e deduplicação."""
import csv
import hashlib
import json
import re
import unicodedata
from pathlib import Path

SUPPORTED = {".txt", ".json", ".jsonl", ".csv"}
WA_HEADER = re.compile(
    r"^\[?\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4},?\s+"
    r"\d{1,2}:\d{2}(?::\d{2})?(?:\s*[AP]M)?\]?\s*(?:-\s*)?(.*)$",
    re.IGNORECASE,
)
WA_MEDIA = {"<mídia oculta>", "<media omitted>", "imagem omitida", "vídeo omitido",
            "áudio omitido", "mensagem apagada", "this message was deleted"}
PATTERNS = {
    "EMAIL": re.compile(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}"),
    "CPF": re.compile(r"(?<!\d)\d{3}\.?\d{3}\.?\d{3}-?\d{2}(?!\d)"),
    "PHONE": re.compile(r"(?<!\w)(?:\+55[\s-]*)?(?:\(\d{2}\)|\d{2})[\s-]*9?\d{4}[\s-]?\d{4}(?!\w)"),
    "URL": re.compile(r"https?://[^\s<>]+", re.IGNORECASE),
}


def normalize(text):
    text = unicodedata.normalize("NFC", text.replace("\r\n", "\n").replace("\r", "\n"))
    text = "".join(c for c in text if c in "\n\t" or unicodedata.category(c) not in {"Cc", "Cf"})
    text = "\n".join(re.sub(r"[ \t]+", " ", line).strip() for line in text.split("\n"))
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def redact(text):
    counts = {}
    for label, pattern in PATTERNS.items():
        text, count = pattern.subn(f"[{label}]", text)
        if count:
            counts[label] = count
    return text, counts


def whatsapp_messages(text):
    current = None
    for line in text.splitlines():
        match = WA_HEADER.match(line.lstrip("\u200e\u200f"))
        if match:
            if current:
                yield current
            payload = match.group(1)
            speaker, separator, body = payload.partition(": ")
            current = body if separator and speaker else None
        elif current is not None:
            current += "\n" + line
    if current:
        yield current


def _text_field(value, field):
    if isinstance(value, str):
        return value
    if isinstance(value, dict) and isinstance(value.get(field), str):
        return value[field]
    raise ValueError("Registro sem campo textual válido")


def read_records(path, field="text", whatsapp=False):
    ext = path.suffix.lower()
    with path.open(encoding="utf-8-sig") as stream:
        if ext == ".txt":
            content = stream.read()
            if whatsapp:
                yield from whatsapp_messages(content)
            else:
                yield content
        elif ext == ".jsonl":
            for line in stream:
                if line.strip():
                    yield _text_field(json.loads(line), field)
        elif ext == ".json":
            value = json.load(stream)
            for item in value if isinstance(value, list) else [value]:
                yield _text_field(item, field)
        elif ext == ".csv":
            for item in csv.DictReader(stream):
                yield _text_field(item, field)
        else:
            raise ValueError("Formato não suportado")


def input_files(source):
    if source.is_symlink():
        raise ValueError("Links simbólicos de entrada não são aceitos")
    if source.is_file():
        if source.suffix.lower() not in SUPPORTED:
            raise ValueError("Formato não suportado")
        return [source]
    if not source.is_dir():
        raise ValueError("Entrada inexistente")
    return sorted(p for p in source.rglob("*") if p.is_file() and not p.is_symlink()
                  and p.suffix.lower() in SUPPORTED)


def prepare(source, output, *, field="text", whatsapp=False, privacy=True):
    """Gera JSONL sem sobrescrever arquivos; remove saída parcial em caso de falha."""
    source, output = Path(source), Path(output)
    if source.is_dir() and output.resolve().is_relative_to(source.resolve()):
        raise ValueError("A saída precisa ficar fora da pasta de entrada")
    files = input_files(source)
    if not files:
        raise ValueError("Nenhum arquivo de entrada suportado")
    seen = set()
    report = {"files": len(files), "accepted": 0, "duplicates": 0, "empty": 0, "redactions": {}}
    output.parent.mkdir(parents=True, exist_ok=True)
    stream = output.open("x", encoding="utf-8", newline="\n")
    try:
        with stream:
            for path in files:
                for raw in read_records(path, field, whatsapp):
                    text = normalize(raw)
                    if not text or (whatsapp and text.casefold() in WA_MEDIA):
                        report["empty"] += 1
                        continue
                    if privacy:
                        text, counts = redact(text)
                        for key, count in counts.items():
                            report["redactions"][key] = report["redactions"].get(key, 0) + count
                    digest = hashlib.sha256(text.encode("utf-8")).digest()
                    if digest in seen:
                        report["duplicates"] += 1
                        continue
                    seen.add(digest)
                    stream.write(json.dumps({"text": text}, ensure_ascii=False) + "\n")
                    report["accepted"] += 1
    except BaseException:
        output.unlink(missing_ok=True)
        raise
    return report
