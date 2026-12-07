"""Armazenamento privado e fila SQLite compartilhada entre API e worker."""
import json
import os
import re
import sqlite3
import shutil
import time
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

from .core import SUPPORTED
from .server_storage import artifact_sizes, require_space

MAX_UPLOAD = 64 * 1024 * 1024
MAX_SOURCES = 10000
ID = re.compile(r"[a-f0-9]{32}")


class SourceBusy(ValueError):
    """A source is referenced by a pending or running job."""


class Store:
    def __init__(self, root):
        self.root = Path(root).expanduser().resolve()
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.inputs = self.root / "inputs"
        self.outputs = self.root / "outputs"
        self.scratch = self.root / "scratch"
        for folder in (self.inputs, self.outputs, self.scratch):
            if folder.is_symlink():
                raise ValueError("Diretório de dados não pode ser link simbólico")
            folder.mkdir(mode=0o700, exist_ok=True)
        self.database = self.root / "jobs.sqlite"
        if self.database.is_symlink():
            raise ValueError("Banco inválido")
        with self.connection() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("""CREATE TABLE IF NOT EXISTS jobs (
                id TEXT PRIMARY KEY, state TEXT NOT NULL, sources TEXT NOT NULL,
                options TEXT NOT NULL, created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                done INTEGER NOT NULL DEFAULT 0, total INTEGER NOT NULL DEFAULT 0,
                cancel INTEGER NOT NULL DEFAULT 0, report TEXT, error TEXT
            )""")
            db.execute("CREATE TABLE IF NOT EXISTS worker_devices (id INTEGER PRIMARY KEY CHECK(id=1), devices TEXT NOT NULL, release TEXT NOT NULL)")
            db.execute("""CREATE TABLE IF NOT EXISTS worker_health (
                id INTEGER PRIMARY KEY CHECK(id=1), seen REAL NOT NULL,
                release TEXT NOT NULL, state TEXT NOT NULL
            )""")

    @contextmanager
    def connection(self):
        db = sqlite3.connect(self.database, timeout=15)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def input_path(self, relative=".", *, directory=False):
        if not isinstance(relative, str) or len(relative) > 1024 or "\\" in relative or "\x00" in relative:
            raise ValueError("Caminho inválido")
        parts = [] if relative == "." else relative.split("/")
        if any(not p or p.startswith(".") or ":" in p for p in parts):
            raise ValueError("Caminho inválido")
        current = self.inputs
        for part in parts:
            current = current / part
            if current.is_symlink():
                raise ValueError("Links simbólicos não permitidos")
        if not current.resolve().is_relative_to(self.inputs):
            raise ValueError("Caminho fora da área de entrada")
        if directory and not current.is_dir():
            raise ValueError("Pasta não encontrada")
        if not directory and (not current.is_file() or current.suffix.lower() not in SUPPORTED):
            raise ValueError("Arquivo não encontrado ou incompatível")
        return current

    def sources(self, folder):
        root = self.input_path(folder, directory=True)
        result = []
        for base, dirs, files in os.walk(root, followlinks=False):
            dirs[:] = sorted(d for d in dirs if not d.startswith(".") and not (Path(base)/d).is_symlink())
            for name in sorted(files):
                p = Path(base)/name
                if name.startswith(".") or p.is_symlink() or not p.is_file() or p.suffix.lower() not in SUPPORTED:
                    continue
                result.append(p.relative_to(self.inputs).as_posix())
                if len(result) > MAX_SOURCES:
                    raise ValueError("Limite de arquivos por tarefa excedido")
        if not result:
            raise ValueError("Nenhum arquivo suportado na pasta")
        return result

    def browse(self, folder):
        root = self.input_path(folder, directory=True)
        entries = []
        for p in sorted(root.iterdir(), key=lambda p: (not p.is_dir(), p.name.casefold())):
            if p.name.startswith(".") or p.is_symlink():
                continue
            if p.is_dir() or (p.is_file() and p.suffix.lower() in SUPPORTED):
                entries.append({"name": p.name, "path": p.relative_to(self.inputs).as_posix(),
                                "folder": p.is_dir(), "bytes": p.stat().st_size if p.is_file() else None})
            if len(entries) >= 2000:
                break
        return entries

    @contextmanager
    def editable_source(self, relative):
        """Serializa edição/exclusão com a admissão de tarefas."""
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            path = self.input_path(relative)
            canonical = path.relative_to(self.inputs).as_posix()
            for row in db.execute("SELECT sources FROM jobs WHERE state IN ('queued','running')"):
                if canonical in json.loads(row["sources"]):
                    raise SourceBusy("Documento em uso por uma tarefa pendente ou em execução")
            yield path

    def create(self, sources, options):
        job_id = uuid4().hex
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            require_space(self.root)
            if not sources or len(sources) > MAX_SOURCES:
                raise ValueError("Quantidade de fontes inválida")
            sources = sorted({self.input_path(p).relative_to(self.inputs).as_posix() for p in sources})
            pending = db.execute("SELECT count(*) FROM jobs WHERE state IN ('queued','running')").fetchone()[0]
            if pending >= 100:
                raise ValueError("Fila cheia")
            db.execute("INSERT INTO jobs(id,state,sources,options) VALUES(?,'queued',?,?)",
                       (job_id, json.dumps(sources), json.dumps(options)))
        return job_id

    def get(self, job_id):
        if not ID.fullmatch(job_id):
            return None
        with self.connection() as db:
            row = db.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
        return self.public(row) if row else None

    @staticmethod
    def public(row):
        result = {k: row[k] for k in ("id", "state", "created", "done", "total", "error")}
        result["report"] = json.loads(row["report"]) if row["report"] else None
        result["cancel_requested"] = bool(row["cancel"])
        return result

    def list(self):
        with self.connection() as db:
            rows = db.execute("SELECT * FROM jobs ORDER BY created DESC, rowid DESC LIMIT 100").fetchall()
        return [self.public(r) for r in rows]

    def results(self, offset=0, limit=25):
        with self.connection() as db:
            total = db.execute("SELECT count(*) FROM jobs WHERE state IN ('completed','purging')").fetchone()[0]
            rows = db.execute("SELECT * FROM jobs WHERE state IN ('completed','purging') ORDER BY created DESC,rowid DESC LIMIT ? OFFSET ?", (limit, offset)).fetchall()
        items = []
        for row in rows:
            job = self.public(row)
            try:
                job["artifacts"] = artifact_sizes(self.output_dir(job["id"]))
            except (OSError, ValueError):
                job["artifacts"] = {}
            items.append(job)
        return {"items": items, "total": total, "offset": offset, "limit": limit}

    def purge_result(self, job_id):
        """Marca o resultado indisponível antes de removê-lo; permite repetir falhas."""
        folder = self.output_dir(job_id)
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT state FROM jobs WHERE id=?", (job_id,)).fetchone()
            if not row:
                raise ValueError("Tarefa inexistente")
            if row["state"] == "purged":
                return
            if row["state"] not in {"completed", "purging"}:
                raise SourceBusy("Somente resultados concluídos podem ser excluídos")
            db.execute("UPDATE jobs SET state='purging' WHERE id=?", (job_id,))
        # O worker nunca escreve em uma tarefa concluída.
        if folder.exists():
            try:
                shutil.rmtree(folder)
            except FileNotFoundError:
                if folder.exists():
                    raise
        with self.connection() as db:
            db.execute("UPDATE jobs SET state='purged' WHERE id=? AND state='purging'", (job_id,))

    def scratch_dir(self, job_id):
        if not ID.fullmatch(job_id):
            raise ValueError("Tarefa inválida")
        path = self.scratch / job_id
        if path.is_symlink():
            raise ValueError("Diretório temporário inválido")
        return path

    def claim(self):
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM jobs WHERE state='queued' ORDER BY created,rowid LIMIT 1").fetchone()
            if row is None:
                return None
            db.execute("UPDATE jobs SET state='running' WHERE id=?", (row["id"],))
            return dict(row)

    def progress(self, job_id, done, total):
        with self.connection() as db:
            db.execute("UPDATE jobs SET done=?,total=? WHERE id=? AND state='running'", (done,total,job_id))

    def cancel(self, job_id):
        with self.connection() as db:
            row = db.execute("UPDATE jobs SET cancel=1,state=CASE WHEN state='queued' THEN 'cancelled' ELSE state END WHERE id=? AND state IN ('queued','running')", (job_id,))
            return row.rowcount == 1

    def cancelled(self, job_id):
        with self.connection() as db:
            row = db.execute("SELECT cancel FROM jobs WHERE id=?", (job_id,)).fetchone()
        return not row or bool(row[0])

    def finish(self, job_id, state, report=None, error=None):
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT state,cancel FROM jobs WHERE id=?", (job_id,)).fetchone()
            if not row or row["state"] != "running":
                return None
            if row["cancel"] and state == "completed":
                state, report = "cancelled", None
            db.execute("UPDATE jobs SET state=?,report=?,error=? WHERE id=?",
                       (state, json.dumps(report) if report is not None else None, error, job_id))
            return state

    def publish_devices(self, devices):
        with self.connection() as db:
            db.execute("INSERT OR REPLACE INTO worker_devices VALUES(1,?,?)",
                       (json.dumps(devices), os.environ.get("PTGTP_RELEASE", "local")))

    def devices(self):
        with self.connection() as db:
            row = db.execute("SELECT devices,release FROM worker_devices WHERE id=1").fetchone()
        health = self.health()["worker"]
        if (row and health and health["state"] in {"idle", "working"} and health["age_seconds"] <= 30
                and row["release"] == health["release"] == os.environ.get("PTGTP_RELEASE", "local")):
            return json.loads(row["devices"])
        return [["cpu", "CPU"]]

    def heartbeat(self, state):
        if state not in {"idle", "working", "stopped"}:
            raise ValueError("Estado inválido")
        release = os.environ.get("PTGTP_RELEASE", "local")
        with self.connection() as db:
            db.execute("""INSERT INTO worker_health(id,seen,release,state) VALUES(1,?,?,?)
                          ON CONFLICT(id) DO UPDATE SET seen=excluded.seen,
                          release=excluded.release,state=excluded.state""",
                       (time.time(), release, state))

    def health(self):
        with self.connection() as db:
            worker = db.execute("SELECT seen,release,state FROM worker_health WHERE id=1").fetchone()
            queue = dict(db.execute("SELECT state,count(*) FROM jobs WHERE state IN ('queued','running') GROUP BY state").fetchall())
        return {"release": os.environ.get("PTGTP_RELEASE", "local"),
                "database": "ok", "queued": queue.get("queued", 0), "running": queue.get("running", 0),
                "worker": None if worker is None else {
                    "release": worker["release"], "state": worker["state"],
                    "age_seconds": round(max(0, time.time() - worker["seen"]), 1)}}

    def interrupted(self):
        with self.connection() as db:
            rows = db.execute("SELECT id FROM jobs WHERE state='running'").fetchall()
        return [r[0] for r in rows]

    def output_dir(self, job_id):
        if not ID.fullmatch(job_id):
            raise ValueError("Tarefa inválida")
        p = self.outputs / job_id
        if p.is_symlink():
            raise ValueError("Diretório de saída inválido")
        return p
