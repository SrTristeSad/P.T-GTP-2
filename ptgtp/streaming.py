"""Leitura incremental e agrupamento por tamanho, sem truncar registros."""
import json

READ_CHARS = 65536
DEFAULT_RECORD_LIMIT = 16 * 1024 * 1024
DEFAULT_BATCH_CHARS = 512 * 1024


def bounded_lines(stream, limit=DEFAULT_RECORD_LIMIT):
    while True:
        line = stream.readline(limit + 2)
        if not line:
            return
        if len(line.rstrip("\r\n")) > limit:
            raise ValueError("Linha excede o limite de caracteres por registro")
        yield line


def bounded_read(stream, limit=DEFAULT_RECORD_LIMIT):
    text = stream.read(limit + 1)
    if len(text) > limit:
        raise ValueError("Documento excede o limite de caracteres por registro; divida a fonte")
    return text


def json_records(stream, limit=DEFAULT_RECORD_LIMIT):
    """Lê elementos de um array JSON sem carregar o array inteiro.

    Objetos isolados e strings são aceitos como um registro, dentro do limite.
    Rejeita JSON incompleto, vírgula final e conteúdo extra.
    """
    decoder = json.JSONDecoder()
    buffer = ""
    pos = 0
    eof = False

    def refill():
        nonlocal buffer, pos, eof
        buffer = buffer[pos:]
        pos = 0
        chunk = stream.read(READ_CHARS)
        if not chunk:
            eof = True
        buffer += chunk

    def peek():
        nonlocal pos
        while True:
            while pos < len(buffer) and buffer[pos] in " \t\r\n":
                pos += 1
            if pos < len(buffer):
                return buffer[pos]
            if eof:
                return None
            refill()

    def value():
        nonlocal pos
        if peek() is None:
            raise ValueError("JSON incompleto")
        if buffer[pos] not in '"{':
            raise ValueError("Registro JSON deve ser texto ou objeto")
        while True:
            try:
                item, end = decoder.raw_decode(buffer, pos)
            except json.JSONDecodeError as exc:
                if eof:
                    raise ValueError("JSON inválido ou incompleto") from exc
                if len(buffer) - pos > limit:
                    raise ValueError("Registro JSON excede o limite de caracteres") from exc
                refill()
                continue
            if end - pos > limit:
                raise ValueError("Registro JSON excede o limite de caracteres")
            pos = end
            return item

    first = peek()
    if first != "[":
        yield value()
        if peek() is not None:
            raise ValueError("Conteúdo extra após JSON")
        return

    pos += 1
    if peek() == "]":
        pos += 1
    else:
        while True:
            yield value()
            separator = peek()
            if separator == "]":
                pos += 1
                break
            if separator != ",":
                raise ValueError("Array JSON inválido")
            pos += 1
    if peek() is not None:
        raise ValueError("Conteúdo extra após JSON")


def bounded_batches(items, *, max_records=32, max_chars=DEFAULT_BATCH_CHARS,
                    record_limit=DEFAULT_RECORD_LIMIT, check_cancel=None):
    if max_records < 1 or max_chars < 1 or record_limit < 1:
        raise ValueError("Limites de lote inválidos")
    batch, chars = [], 0
    for text, category in items:
        if check_cancel:
            check_cancel()
        size = len(text)
        if size > record_limit:
            raise ValueError("Texto excede o limite por registro; divida a fonte")
        if batch and (len(batch) >= max_records or chars + size > max_chars):
            yield batch
            batch, chars = [], 0
        batch.append((text, category))
        chars += size
    if batch:
        yield batch
