"""Fila de backups web. Sem elevação de privilégio ou restauração pela API."""
import os
import re
import shutil
import time
from uuid import uuid4

from .backup_data import config_bytes, create, verify_or_extract
from .server_storage import require_space

IDENTIFIER = re.compile(r"[a-f0-9]{32}")
MAX_BACKUPS = 20


class BackupBusy(ValueError):
    pass


class BackupManager:
    def __init__(self, store):
        self.store = store
        self.folder = store.root / "backups"
        if self.folder.is_symlink():
            raise ValueError("Área de backups inválida")
        self.folder.mkdir(mode=0o700, exist_ok=True)
        with store.connection() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS web_backups (
                id TEXT PRIMARY KEY, state TEXT NOT NULL,
                created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                bytes INTEGER NOT NULL DEFAULT 0, error TEXT
            )""")

    def path(self, identifier, suffix=".zip"):
        if not isinstance(identifier, str) or not IDENTIFIER.fullmatch(identifier):
            raise ValueError("Backup inválido")
        path = self.folder / (identifier + suffix)
        if path.is_symlink():
            raise ValueError("Backup inválido")
        return path

    def active(self):
        with self.store.connection() as db:
            return bool(db.execute("SELECT 1 FROM web_backups WHERE state IN ('queued','running') LIMIT 1").fetchone())

    def list(self):
        with self.store.connection() as db:
            return [dict(row) for row in db.execute("SELECT * FROM web_backups ORDER BY created DESC,rowid DESC")]

    def get(self, identifier):
        self.path(identifier)
        with self.store.connection() as db:
            row = db.execute("SELECT * FROM web_backups WHERE id=?", (identifier,)).fetchone()
        return dict(row) if row else None

    def request(self, password):
        """Chamado sob o lock de mutações HTTP; o worker recebe apenas a config portátil."""
        values = {"PTGTP_DATA_DIR": "/var/lib/ptgtp", "PTGTP_ADMIN_PASSWORD": password}
        for key in ("PTGTP_PORT", "PTGTP_MIN_FREE_MIB"):
            if key in os.environ:
                values[key] = os.environ[key]
        raw = config_bytes("".join(f"{k}={v}\n" for k,v in values.items()).encode("ascii"))
        require_space(self.folder)
        identifier = uuid4().hex
        secret = self.path(identifier, ".request")
        created = False
        try:
            with self.store.connection() as db:
                db.execute("BEGIN IMMEDIATE")
                if db.execute("SELECT 1 FROM jobs WHERE state IN ('queued','running','purging') LIMIT 1").fetchone():
                    raise BackupBusy("Aguarde as tarefas e exclusões terminarem antes do backup")
                if db.execute("SELECT 1 FROM web_backups WHERE state IN ('queued','running') LIMIT 1").fetchone():
                    raise BackupBusy("Já existe um backup em preparação")
                if db.execute("SELECT count(*) FROM web_backups").fetchone()[0] >= MAX_BACKUPS:
                    raise BackupBusy("Limite de backups atingido; exclua um registro antigo")
                fd = os.open(secret, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                created = True
                with os.fdopen(fd, "wb") as stream:
                    stream.write(raw)
                db.execute("INSERT INTO web_backups(id,state) VALUES(?,'queued')", (identifier,))
            return identifier
        except BaseException:
            if created:
                secret.unlink(missing_ok=True)
            raise

    def claim(self):
        with self.store.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT id FROM web_backups WHERE state='queued' ORDER BY rowid LIMIT 1").fetchone()
            if row is None:
                return None
            identifier = row["id"]
            db.execute("UPDATE web_backups SET state='running' WHERE id=?", (identifier,))
            return identifier

    def finish(self, identifier, state, size=0, error=None):
        with self.store.connection() as db:
            db.execute("UPDATE web_backups SET state=?,bytes=?,error=? WHERE id=? AND state='running'",
                       (state, size, error, identifier))

    def recover(self):
        # Worker exclusivo; não apaga ZIPs válidos ou backups administrativos.
        with self.store.connection() as db:
            rows = db.execute("SELECT id FROM web_backups WHERE state='running'").fetchall()
        for row in rows:
            identifier = row["id"]
            self.path(identifier, ".request").unlink(missing_ok=True)
            self.path(identifier).unlink(missing_ok=True)
            self.finish(identifier, "failed", error="Worker interrompido; crie outro backup")
        # TemporaryDirectory pode sobrar após SIGKILL. O lock exclui compactação concorrente.
        for path in self.folder.glob(".ptgtp-backup-*"):
            if path.is_dir() and not path.is_symlink():
                shutil.rmtree(path)
        known = {item["id"] for item in self.list() if item["state"] == "queued"}
        for path in self.folder.glob("*.request"):
            if IDENTIFIER.fullmatch(path.stem) and path.stem not in known and not path.is_symlink():
                path.unlink(missing_ok=True)

    def process(self, identifier, stop=None):
        target = self.path(identifier)
        secret = self.path(identifier, ".request")
        try:
            last = -10.0
            def checkpoint():
                nonlocal last
                if stop is not None and stop.is_set():
                    raise InterruptedError("Worker interrompido")
                now = time.monotonic()
                if now - last >= 3:
                    require_space(self.folder)
                    self.store.heartbeat("working")
                    last = now
            checkpoint()
            create(self.store.root, secret, target, checkpoint=checkpoint)
            verify_or_extract(target, checkpoint=checkpoint)
            self.finish(identifier, "ready", target.stat().st_size)
        except Exception:
            target.unlink(missing_ok=True)
            self.finish(identifier, "failed", error="Backup não concluído. Verifique espaço e configuração.")
        finally:
            secret.unlink(missing_ok=True)

    def remove(self, identifier):
        row = self.get(identifier)
        if row is None:
            raise ValueError("Backup inexistente")
        if row["state"] not in {"ready", "failed", "queued"}:
            raise BackupBusy("Backup em preparação")
        self.path(identifier).unlink(missing_ok=True)
        self.path(identifier, ".request").unlink(missing_ok=True)
        with self.store.connection() as db:
            db.execute("DELETE FROM web_backups WHERE id=?", (identifier,))
