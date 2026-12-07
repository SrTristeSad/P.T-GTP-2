"""Detecção conservadora de quase duplicatas lexicais, com índice em disco."""
import hashlib
import math
import re
import sqlite3
import tempfile
import unicodedata
from pathlib import Path
from collections import Counter

WORDS = re.compile(r"\w+", re.UNICODE)
NEGATIONS = {"não", "nao", "nunca", "nem", "jamais", "sem", "not", "never", "no", "without"}


def fingerprint(text):
    words = WORDS.findall(unicodedata.normalize("NFC", text.casefold()))
    if len(words) < 25:
        return None
    shingles = sorted({
        hashlib.blake2b(" ".join(words[i:i+3]).encode("utf-8"), digest_size=8).digest()
        for i in range(len(words)-2)
    })
    if len(shingles) < 20:
        return None
    # Não confundir versões que mudam quantidades ou negações explícitas.
    numbers = re.findall(r"[-+]?\d+(?:[.,]\d+)*", text)
    guard = repr((numbers, sorted(Counter(w for w in words if w in NEGATIONS).items())))
    return shingles, hashlib.sha256(guard.encode("utf-8")).digest()


class NearDuplicateIndex:
    """Jaccard de trigramas de palavras, com filtro de prefixo e verificação exata.

    Mantém somente assinaturas, não textos brutos; arquivo temporário removido ao fechar.
    """
    def __init__(self, threshold=0.85, folder=None):
        if not 0.8 <= threshold <= 1.0:
            raise ValueError("Limiar de similaridade deve estar entre 0,80 e 1")
        self.threshold = threshold
        self.folder = folder

    def __enter__(self):
        self.temp = tempfile.TemporaryDirectory(prefix="ptgtp-dedup-", dir=self.folder)
        try:
            self.db = sqlite3.connect(Path(self.temp.name) / "index.sqlite")
            self.db.execute("PRAGMA cache_size=-8192")
            self.db.execute("PRAGMA temp_store=FILE")
            self.db.executescript("""
                CREATE TABLE docs(id INTEGER PRIMARY KEY, size INTEGER, signature BLOB,
                                  guard BLOB, partition TEXT);
                CREATE TABLE prefixes(token BLOB, doc INTEGER);
                CREATE INDEX prefix_token ON prefixes(token);
            """)
        except BaseException:
            if hasattr(self, "db"):
                self.db.close()
            self.temp.cleanup()
            raise
        return self

    def __exit__(self, *args):
        try:
            self.db.close()
        finally:
            self.temp.cleanup()

    def check(self, text, partition="train", check_cancel=None):
        """Retorna a partição do primeiro equivalente retido, ou indexa o texto."""
        value = fingerprint(text)
        if value is None:
            return None
        tokens, guard = value
        size = len(tokens)
        prefix = tokens[:size - math.ceil(self.threshold * size - 1e-10) + 1]
        low = math.ceil(self.threshold * size - 1e-10)
        high = math.floor(size / self.threshold + 1e-10)
        query_set = set(tokens)
        visited = set()
        for token in prefix:
            if check_cancel:
                check_cancel()
            rows = self.db.execute(
                """SELECT d.id, d.signature, d.partition FROM prefixes p
                   JOIN docs d ON d.id=p.doc
                   WHERE p.token=? AND d.size BETWEEN ? AND ? AND d.guard=?
                   ORDER BY d.id""", (token, low, high, guard))
            for doc_id, signature, prior in rows:
                if check_cancel:
                    check_cancel()
                if doc_id in visited:
                    continue
                visited.add(doc_id)
                other = {signature[i:i+8] for i in range(0, len(signature), 8)}
                overlap = len(query_set & other)
                if overlap / (size + len(other) - overlap) >= self.threshold:
                    return prior
        cursor = self.db.execute("INSERT INTO docs(size, signature, guard, partition) VALUES(?,?,?,?)",
                                 (size, b"".join(tokens), guard, partition))
        self.db.executemany("INSERT INTO prefixes VALUES(?,?)", ((token, cursor.lastrowid) for token in prefix))
        return None



class ExactDuplicateIndex:
    """Índice global SHA-256 em disco, sem manter um dicionário crescente na RAM."""
    def __init__(self, folder=None):
        self.folder = folder

    def __enter__(self):
        self.temp = tempfile.TemporaryDirectory(prefix="ptgtp-exact-", dir=self.folder)
        try:
            self.db = sqlite3.connect(Path(self.temp.name) / "index.sqlite")
            self.db.execute("PRAGMA cache_size=-8192")
            self.db.execute("PRAGMA temp_store=FILE")
            self.db.execute("CREATE TABLE records(digest BLOB PRIMARY KEY, partition TEXT NOT NULL) WITHOUT ROWID")
        except BaseException:
            if hasattr(self, "db"):
                self.db.close()
            self.temp.cleanup()
            raise
        return self

    def __exit__(self, *args):
        try:
            self.db.close()
        finally:
            self.temp.cleanup()

    def lookup(self, digest):
        row = self.db.execute("SELECT partition FROM records WHERE digest=?", (digest,)).fetchone()
        return row[0] if row else None

    def add(self, digest, partition):
        self.db.execute("INSERT INTO records VALUES(?,?)", (digest, partition))
