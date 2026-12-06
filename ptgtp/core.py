"""Limpeza conservadora, importação e deduplicação."""
import csv
import hashlib
import json
import re
import random
from contextlib import ExitStack
import unicodedata
from pathlib import Path

from .documents import read_document
from .cleanup import clean_contents
from .dedup import NearDuplicateIndex
from .quality import assess, new_summary, accumulate
from .privacy import redact
from .hardware import resolve_device
from .tokenization import LocalTokenizer, PROFILES, export_rows
from itertools import islice
from .library import is_library_record, CATEGORIES

DOCUMENTS = {".pdf", ".docx", ".html", ".htm"}
SUPPORTED = {".txt", ".md", ".json", ".jsonl", ".csv"} | DOCUMENTS
WA_HEADER = re.compile(
    r"^\[?\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4},?\s+"
    r"\d{1,2}:\d{2}(?::\d{2})?(?:\s*[AP]M)?\]?\s*(?:-\s*)?(.*)$",
    re.IGNORECASE,
)
WA_MEDIA = {"<mídia oculta>", "<media omitted>", "imagem omitida", "vídeo omitido",
            "áudio omitido", "mensagem apagada", "this message was deleted"}
def normalize(text):
    text = unicodedata.normalize("NFC", text.replace("\r\n", "\n").replace("\r", "\n"))
    text = "".join(c for c in text if c in "\n\t\u200c\u200d" or unicodedata.category(c) not in {"Cc", "Cf"})
    text = "\n".join(re.sub(r"[ \t]+", " ", line).strip() for line in text.split("\n"))
    return re.sub(r"\n{3,}", "\n\n", text).strip()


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


def read_whatsapp(text):
    if not any(WA_HEADER.match(line.lstrip("\u200e\u200f")) for line in text.splitlines()):
        raise ValueError("Nenhum cabeçalho de WhatsApp reconhecido")
    for message in whatsapp_messages(text):
        if normalize(message).casefold() not in WA_MEDIA:
            yield message


def clean_library_text(text, category, *, neural=True, device="cpu", batch_size=128):
    """Prévia e salvamento compartilham a mesma limpeza determinística."""
    if category not in CATEGORIES:
        raise ValueError("Categoria inválida")
    raw = read_whatsapp(text) if category == "whatsapp" else [text]
    records, counts = [], {}
    iterator = iter(raw)
    while batch := list(islice(iterator, 32)):
        items = ((normalize(value), category) for value in batch)
        for value, contextual in clean_contents(items, neural=neural, device=device, batch_size=batch_size):
            for label, count in contextual.items():
                counts[label] = counts.get(label, 0) + count
            value, found = redact(value)
            for label, count in found.items():
                counts[label] = counts.get(label, 0) + count
            if value.strip():
                records.append(value)
    if not records:
        raise ValueError("Nenhum texto útil encontrado")
    return records, counts


def _text_field(value, field):
    if isinstance(value, str):
        return value
    if isinstance(value, dict) and isinstance(value.get(field), str):
        return value[field]
    raise ValueError("Registro sem campo textual válido")


def _read_categorized(path, field="text", whatsapp=False, category="other"):
    """Retorna (texto, categoria); None marca registros já limpos."""
    ext = path.suffix.lower()
    if ext in DOCUMENTS:
        for text in read_document(path):
            yield text, category
        return
    with path.open(encoding="utf-8-sig") as stream:
        if ext in {".txt", ".md"}:
            content = stream.read()
            if whatsapp and ext == ".txt":
                for text in read_whatsapp(content):
                    yield text, "whatsapp"
            else:
                yield content, category
        elif ext == ".jsonl":
            for line in stream:
                if line.strip():
                    yield _text_field(json.loads(line), field), category
        elif ext == ".json":
            value = json.load(stream)
            for item in value if isinstance(value, list) else [value]:
                if is_library_record(item):
                    kind = item.get("category")
                    if kind not in CATEGORIES:
                        raise ValueError("Categoria da biblioteca inválida")
                    if "cleaned_records" in item:
                        records = item["cleaned_records"]
                        if not isinstance(records, list) or not records or not all(isinstance(x, str) and x.strip() for x in records):
                            raise ValueError("Registros limpos inválidos")
                        for text in records:
                            yield text, None
                        continue
                    body = _text_field(item, "text")
                    if kind == "whatsapp":
                        for text in read_whatsapp(body):
                            yield text, kind
                    else:
                        yield body, kind
                else:
                    yield _text_field(item, field), category
        elif ext == ".csv":
            for item in csv.DictReader(stream):
                yield _text_field(item, field), category
        else:
            raise ValueError("Formato não suportado")


def read_records(path, field="text", whatsapp=False):
    for text, _ in _read_categorized(path, field, whatsapp):
        yield text


def _processed_records(path, field, whatsapp, category, advanced, privacy, batch_size, check_cancel, device):
    iterator = iter(_read_categorized(path, field, whatsapp, category))
    while batch := list(islice(iterator, 32)):
        check_cancel()
        normalized = [(normalize(text), kind) for text, kind in batch]
        if advanced:
            yield from clean_contents(normalized, privacy=privacy, batch_size=batch_size, check_cancel=check_cancel, device=device)
        else:
            for text, _ in normalized:
                yield text, {}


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


class ProcessingCancelled(Exception):
    """Cancelamento solicitado pelo usuário."""


def prepare(source, output, *, field="text", whatsapp=False, privacy=True,
            validation_output=None, validation_fraction=0.1, seed=42,
            progress=None, cancelled=None, advanced=False, category="other", batch_size=128,
            near_duplicates=False, similarity_threshold=0.85,
            quality_report=None, quality_neural=True,
            profile="text", tokenizer_path=None, max_tokens=2048, device="cpu"):
    """Escreve JSONL sem sobrescrever; separa arquivos-fonte inteiros quando solicitado."""
    if category not in CATEGORIES or not 1 <= batch_size <= 4096:
        raise ValueError("Categoria ou lote inválido")
    if profile not in PROFILES or not 2 <= max_tokens <= 131072:
        raise ValueError("Perfil ou limite de tokens inválido")
    if profile == "tokens" and not tokenizer_path:
        raise ValueError("Selecione um tokenizer.json local")
    def check_cancel():
        if cancelled and cancelled():
            raise ProcessingCancelled()
    sources = [Path(source)] if isinstance(source, (str, Path)) else [Path(p) for p in source]
    output = Path(output)
    validation = Path(validation_output) if validation_output is not None else None
    targets = [output] if validation is None else [output, validation]
    quality_path = Path(quality_report) if quality_report is not None else None
    if quality_path is not None:
        targets.append(quality_path)
    manifest = output.with_name(output.stem + ".manifest.json") if profile == "tokens" else None
    if manifest is not None:
        targets.append(manifest)
    if len({p.resolve() for p in targets}) != len(targets):
        raise ValueError("As saídas devem ser diferentes")
    for target in targets:
        if any(p.is_dir() and target.resolve().is_relative_to(p.resolve()) for p in sources):
            raise ValueError("A saída precisa ficar fora da pasta de entrada")
    files = sorted({p.resolve() for source in sources for p in input_files(source)})
    if profile == "tokens":
        tokenizer_source = Path(tokenizer_path).resolve()
        if any(p.resolve() == tokenizer_source for p in targets):
            raise ValueError("A saída não pode ser o tokenizer")
        files = [p for p in files if p != tokenizer_source]
    if not files:
        raise ValueError("Nenhum arquivo de entrada suportado")
    validation_files = set()
    if validation is not None:
        if not 0 < validation_fraction < 1:
            raise ValueError("A fração de validação deve estar entre 0 e 1")
        if len(files) < 2:
            raise ValueError("A divisão por fonte exige pelo menos dois arquivos")
        shuffled = files.copy()
        random.Random(seed).shuffle(shuffled)
        count = max(1, min(len(files) - 1, round(len(files) * validation_fraction)))
        validation_files = set(shuffled[:count])

    neural_enabled = advanced or (quality_path is not None and quality_neural)
    if neural_enabled:
        resolve_device(device)
    seen = {}
    report = {"files": len(files), "accepted": 0, "duplicates": 0, "empty": 0, "redactions": {}, "cleanup": {}, "advanced": advanced, "near_duplicates": 0, "cross_split_duplicates": 0,
              "near_enabled": near_duplicates}
    if quality_path is not None:
        report["quality"] = new_summary()
    partition_rows = {"train": 0, "validation": 0}
    report["profile"] = profile
    report["neural_device"] = device if neural_enabled else None
    report["output_rows"] = partition_rows
    if profile == "tokens":
        report["tokens"] = {"train": 0, "validation": 0}
    if validation is not None:
        report["split"] = {"train": 0, "validation": 0,
                           "train_files": len(files) - len(validation_files),
                           "validation_files": len(validation_files)}
    created = []
    try:
        with ExitStack() as stack:
            near_index = stack.enter_context(NearDuplicateIndex(similarity_threshold)) if near_duplicates else None
            tokenizer = LocalTokenizer(tokenizer_path) if profile == "tokens" else None
            streams = {}
            for target in targets:
                target.parent.mkdir(parents=True, exist_ok=True)
                stream = target.open("x", encoding="utf-8", newline="\n")
                created.append(target)
                streams[target] = stack.enter_context(stream)
            # Prefer training copies when a duplicate appears in both partitions.
            for index, path in enumerate(sorted(files, key=lambda p: p in validation_files)):
                if cancelled and cancelled():
                    raise ProcessingCancelled()
                if progress:
                    progress(index, len(files))
                is_validation = path in validation_files
                target = validation if is_validation else output
                for text, contextual in _processed_records(path, field, whatsapp, category, advanced, privacy, batch_size, check_cancel, device):
                    check_cancel()
                    for key, count in contextual.items():
                        report["cleanup"][key] = report["cleanup"].get(key, 0) + count
                    if not text:
                        report["empty"] += 1
                        continue
                    if privacy:
                        text, counts = redact(text)
                        for key, count in counts.items():
                            report["redactions"][key] = report["redactions"].get(key, 0) + count
                    digest = hashlib.sha256(text.encode("utf-8")).digest()
                    partition = "validation" if is_validation else "train"
                    if digest in seen:
                        report["duplicates"] += 1
                        if seen[digest] != partition:
                            report["cross_split_duplicates"] += 1
                        continue
                    if near_index is not None:
                        prior = near_index.check(text, partition, check_cancel)
                        if prior is not None:
                            report["near_duplicates"] += 1
                            if prior != partition:
                                report["cross_split_duplicates"] += 1
                            continue
                    seen[digest] = partition
                    first_row = partition_rows[partition] + 1
                    for row in export_rows(text, profile, tokenizer, max_tokens):
                        check_cancel()
                        streams[target].write(json.dumps(row, ensure_ascii=False) + "\n")
                        partition_rows[partition] += 1
                        if profile == "tokens":
                            report["tokens"][partition] += len(row["input_ids"])
                    if quality_path is not None:
                        result = assess(text, neural=quality_neural, batch_size=batch_size, check_cancel=check_cancel)
                        if contextual.get("alerta_privacidade_neural") and "possivel_dado_privado_neural" not in result["flags"]:
                            result["flags"].append("possivel_dado_privado_neural")
                        accumulate(report["quality"], result)
                        if result["flags"]:
                            entry = {"type": "review", "partition": partition, "row": first_row, **result}
                            if profile == "tokens":
                                entry["row_end"] = partition_rows[partition]
                            streams[quality_path].write(json.dumps(entry, ensure_ascii=False) + "\n")
                    report["accepted"] += 1
                    if validation is not None:
                        report["split"]["validation" if is_validation else "train"] += 1
            if cancelled and cancelled():
                raise ProcessingCancelled()
            if validation is not None and not all(report["split"][key] for key in ("train", "validation")):
                raise ValueError("Partição vazia após limpeza; use mais fontes independentes")
            if quality_path is not None:
                streams[quality_path].write(json.dumps({"type": "summary", "neural": quality_neural, **report["quality"]}, ensure_ascii=False) + "\n")
            if manifest is not None:
                metadata = {"format": "ptgtp-tokenized-v1", "tokenizer_sha256": tokenizer.sha256,
                            "max_tokens": max_tokens, "special_tokens": False, "padding": False,
                            "output_rows": partition_rows, "tokens": report["tokens"]}
                json.dump(metadata, streams[manifest], ensure_ascii=False, indent=2)
                streams[manifest].write("\n")
    except BaseException:
        for target in created:
            target.unlink(missing_ok=True)
        raise
    if progress:
        progress(len(files), len(files))
    return report
