"""Worker independente: tarefas continuam sem navegador ou processo HTTP."""
import json
import os
import shutil
import signal
import time
from threading import Event

from .core import prepare, ProcessingCancelled
from .server_store import Store
from .server_tokenizers import TokenizerRegistry
from .hardware import available_devices, DeviceError
from .server_storage import require_space, LowDiskSpace
from .server_backups import BackupManager


def process_job(store, job, stop=None):
    job_id = job["id"]
    folder = None
    scratch = None
    last_disk_check = 0.0
    last_check = 0.0
    last_heartbeat = 0.0
    cancelled = False

    def check_cancel():
        nonlocal last_check, last_heartbeat, last_disk_check, cancelled
        if stop is not None and stop.is_set():
            return True
        now = time.monotonic()
        if now - last_disk_check >= 1:
            require_space(store.root)
            if folder is not None:
                require_space(folder)
            if scratch is not None:
                require_space(scratch)
            last_disk_check = now
        if now - last_heartbeat >= 5:
            store.heartbeat("working")
            last_heartbeat = now
        if now - last_check >= 0.25:
            cancelled = store.cancelled(job_id)
            last_check = now
        return cancelled

    try:
        require_space(store.root)
        store.heartbeat("working")
        target = store.output_dir(job_id)
        target.mkdir(mode=0o700, exist_ok=False)
        folder = target
        work = store.scratch_dir(job_id)
        work.mkdir(mode=0o700, exist_ok=False)
        scratch = work
        require_space(folder)
        require_space(scratch)
        sources = [store.input_path(p) for p in json.loads(job["sources"])]
        options = json.loads(job["options"])
        tokenizer_id = options.pop("tokenizer_id", None)
        if options.get("profile") == "tokens":
            options["tokenizer_path"] = TokenizerRegistry(store.root).verified_path(tokenizer_id)
        split = options.pop("split")
        quality = options.pop("quality")
        options["quality_neural"] = options.get("advanced", False)
        report = prepare(sources, folder / "train.jsonl",
                         validation_output=folder / "validation.jsonl" if split else None,
                         quality_report=folder / "quality.jsonl" if quality else None,
                         progress=lambda done, total: store.progress(job_id, done, total),
                         cancelled=check_cancel, scratch_dir=scratch, **options)
        if store.cancelled(job_id) or (stop is not None and stop.is_set()):
            raise ProcessingCancelled()
        state = store.finish(job_id, "completed", report=report)
        if state != "completed":
            shutil.rmtree(folder, ignore_errors=True)
    except ProcessingCancelled:
        if folder is not None:
            shutil.rmtree(folder, ignore_errors=True)
        store.finish(job_id, "cancelled")
    except LowDiskSpace:
        if folder is not None:
            shutil.rmtree(folder, ignore_errors=True)
        store.finish(job_id, "failed", error="Espaço livre insuficiente. Libere armazenamento e crie outra tarefa.")
    except Exception as exc:
        if folder is not None:
            shutil.rmtree(folder, ignore_errors=True)
        # Nunca expor texto original, caminhos internos ou exceções detalhadas no painel.
        store.finish(job_id, "failed", error=f"Falha de preparação ({type(exc).__name__}). Revise arquivos e configuração.")
    finally:
        if scratch is not None:
            shutil.rmtree(scratch, ignore_errors=True)


def run(store, stop):
    from filelock import FileLock, Timeout
    lock = FileLock(str(store.root / "worker.lock"), timeout=0)
    try:
        with lock:
            backups = BackupManager(store)
            mutation_lock = FileLock(str(store.root / "mutation.lock"), timeout=0)
            # Recuperação também é exclusiva em relação às operações HTTP.
            with FileLock(str(store.root / "mutation.lock"), timeout=15):
                backups.recover()
            try:
                store.publish_devices(available_devices())
            except DeviceError:
                store.publish_devices([])
            # Sob o lock exclusivo, não existe tarefa usando os temporários antigos.
            for item in store.scratch.iterdir():
                if item.is_dir() and not item.is_symlink():
                    from .server_store import ID
                    if ID.fullmatch(item.name):
                        shutil.rmtree(item)
            # Não publicar resultados parciais de uma execução interrompida.
            for job_id in store.interrupted():
                folder = store.output_dir(job_id)
                if folder.is_dir():
                    shutil.rmtree(folder)
                store.finish(job_id, "failed", error="Worker interrompido. Crie uma nova tarefa.")
            try:
                last_idle = 0.0
                while not stop.is_set():
                    now = time.monotonic()
                    if now - last_idle >= 5:
                        store.heartbeat("idle")
                        last_idle = now
                    try:
                        require_space(store.root)
                        require_space(store.outputs)
                        require_space(store.scratch)
                    except LowDiskSpace:
                        stop.wait(5)
                        continue
                    if (store.root / ".maintenance").exists():
                        stop.wait(0.75)
                        continue
                    if backups.active():
                        try:
                            with mutation_lock:
                                identifier = backups.claim()
                                if identifier:
                                    backups.process(identifier, stop)
                                    last_idle = 0.0
                        except Timeout:
                            stop.wait(0.75)
                        continue
                    job = store.claim()
                    if job is None:
                        stop.wait(0.75)
                    else:
                        process_job(store, job, stop)
                        last_idle = 0.0
            finally:
                store.heartbeat("stopped")
    except Timeout:
        raise SystemExit("Já existe um worker ativo para esta instalação.")


def main():
    root = os.environ.get("PTGTP_DATA_DIR")
    if not root:
        raise SystemExit("Configure PTGTP_DATA_DIR")
    stop = Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    run(Store(root), stop)


if __name__ == "__main__":
    main()
