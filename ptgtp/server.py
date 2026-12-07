"""API web privada, destinada a um administrador por instalação."""
import hashlib
import os
import secrets
from pathlib import Path
from uuid import uuid4

from fastapi import FastAPI, Depends, HTTPException, Request, Response
from fastapi.responses import FileResponse, StreamingResponse, JSONResponse
from fastapi.exceptions import RequestValidationError
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from pydantic import BaseModel, Field

from .core import SUPPORTED
from .library import CATEGORIES
from .server_store import Store, MAX_UPLOAD, MAX_SOURCES, SourceBusy
from .server_library import (preview_text, create_document, update_document, remove_document,
                             page_documents, read_document, RevisionConflict, PreviewBusy)
from .server_tokenizers import TokenizerRegistry, TOKENIZER_LIMIT
from .server_storage import inventory, require_space, LowDiskSpace, ARTIFACTS
from .server_backups import BackupManager, BackupBusy
from .request_limits import RequestBodyLimit
from filelock import FileLock, Timeout
from typing import Literal
from starlette.concurrency import run_in_threadpool

ASSETS = Path(__file__).with_name("web")
DOWNLOADS = set(ARTIFACTS)


class JobRequest(BaseModel):
    folder: str = Field(default=".", max_length=1024)
    files: list[str] = Field(default_factory=list, max_length=MAX_SOURCES)
    category: str = "other"
    advanced: bool = True
    privacy: bool = True
    whatsapp: bool = False
    near_duplicates: bool = False
    quality: bool = True
    split: bool = False
    validation_fraction: float = Field(default=0.1, gt=0, lt=1)
    field: str = Field(default="text", min_length=1, max_length=100)
    profile: Literal["text", "tokens"] = "text"
    tokenizer_id: str | None = Field(default=None, max_length=64)
    max_tokens: int = Field(default=2048, ge=2, le=131072)
    device: str = Field(default="cpu", max_length=32)
    batch_size: int = Field(default=128, ge=1, le=4096)


class TextRequest(BaseModel):
    folder: str = Field(default=".", max_length=1024)
    title: str = Field(min_length=1, max_length=200)
    category: str = "other"
    text: str = Field(min_length=1, max_length=2 * 1024 * 1024)
    origin: str = Field(default="", max_length=300)
    clean: bool = False


class PreviewRequest(BaseModel):
    category: str = "other"
    text: str = Field(min_length=1, max_length=2 * 1024 * 1024)


class EditTextRequest(TextRequest):
    revision: str = Field(pattern=r"^[a-f0-9]{64}$")


class DeleteTextRequest(BaseModel):
    revision: str = Field(pattern=r"^[a-f0-9]{64}$")


class BackupRequest(BaseModel):
    include_credentials: Literal[True]


class FolderRequest(BaseModel):
    parent: str = Field(default=".", max_length=1024)
    name: str = Field(min_length=1, max_length=100)


def safe_name(name):
    if (not name or len(name) > 200 or name.startswith(".") or name.endswith((" ", "."))
            or any(c in name for c in '/\\:*?"<>|') or any(ord(c) < 32 for c in name)):
        raise ValueError("Nome inválido")
    if name.split(".")[0].upper() in {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1,10)), *(f"LPT{i}" for i in range(1,10))}:
        raise ValueError("Nome reservado")
    return name


def create_app(root=None, password=None):
    root = root or os.environ.get("PTGTP_DATA_DIR")
    password = password or os.environ.get("PTGTP_ADMIN_PASSWORD")
    if not root or not password or len(password) < 24 or not password.isascii():
        raise RuntimeError("Configure PTGTP_DATA_DIR e PTGTP_ADMIN_PASSWORD (mínimo 24 caracteres ASCII)")
    expected = hashlib.sha256(password.encode()).digest()
    store = Store(root)
    backups = BackupManager(store)
    registry = TokenizerRegistry(store.root)
    security = HTTPBasic(realm="P.T-GTP-2 Studio")

    def auth(credentials: HTTPBasicCredentials = Depends(security)):
        valid_user = secrets.compare_digest(credentials.username.encode(), b"admin")
        valid_password = secrets.compare_digest(hashlib.sha256(credentials.password.encode()).digest(), expected)
        if not (valid_user and valid_password):
            raise HTTPException(401, "Acesso negado", headers={"WWW-Authenticate": 'Basic realm="P.T-GTP-2 Studio"'})

    def mutation_lock(request: Request):
        # Cabeçalho não simples: um site externo não pode enviá-lo sem preflight CORS.
        if request.headers.get("X-PTGTP-Request") != "1":
            raise HTTPException(403, "Solicitação não autorizada")
        # O lock acompanha toda a mutação, inclusive o upload e a publicação em disco.
        lock = FileLock(str(store.root / "mutation.lock"), timeout=0, thread_local=False)
        try:
            lock.acquire()
        except Timeout:
            raise HTTPException(409, "Outra operação de escrita em andamento")
        try:
            if (store.root / ".maintenance").exists():
                raise HTTPException(503, "Servidor em manutenção")
            yield
        finally:
            lock.release()

    def mutation(_=Depends(mutation_lock)):
        if backups.active():
            raise HTTPException(409, "Backup em preparação. Aguarde a conclusão.")

    app = FastAPI(title="P.T-GTP-2 Studio", docs_url=None, redoc_url=None,
                  openapi_url=None, dependencies=[Depends(auth)])

    app.add_middleware(RequestBodyLimit)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request, exc):
        # Evitar que a resposta de validação devolva conteúdo original ou dados privados.
        return JSONResponse(status_code=422, content={"detail": "Campos inválidos. Revise os valores enviados."})

    @app.middleware("http")
    async def secure_headers(request, call_next):
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = "default-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
        return response

    @app.get("/")
    def index():
        return FileResponse(ASSETS / "index.html", media_type="text/html")

    @app.get("/studio.js")
    def javascript():
        return FileResponse(ASSETS / "studio.js", media_type="application/javascript")

    @app.get("/studio.css")
    def css():
        return FileResponse(ASSETS / "studio.css", media_type="text/css")

    @app.get("/api/backups")
    def list_backups():
        return {"items": backups.list(), "active": backups.active()}

    @app.post("/api/backups", dependencies=[Depends(mutation)], status_code=202)
    def create_backup(body: BackupRequest):
        try:
            identifier = backups.request(password)
            return {"id": identifier, "state": "queued"}
        except BackupBusy as exc:
            raise HTTPException(409, str(exc))
        except LowDiskSpace as exc:
            raise HTTPException(507, str(exc))
        except (OSError, ValueError):
            raise HTTPException(400, "Configuração de backup incompatível ou armazenamento indisponível")

    @app.get("/api/backups/{identifier}/download")
    def download_backup(identifier: str):
        try:
            row = backups.get(identifier)
            if not row or row["state"] != "ready":
                raise ValueError()
            path = backups.path(identifier)
            if not path.is_file():
                raise ValueError()
            stream = path.open("rb")
        except (OSError, ValueError):
            raise HTTPException(404, "Backup indisponível")
        def chunks():
            with stream:
                while chunk := stream.read(1024 * 1024):
                    yield chunk
        from starlette.background import BackgroundTask
        return StreamingResponse(chunks(), media_type="application/zip",
                                 headers={"Content-Disposition": f'attachment; filename="ptgtp-{identifier}.zip"'},
                                 background=BackgroundTask(stream.close))

    @app.post("/api/backups/{identifier}/delete", dependencies=[Depends(mutation_lock)])
    def delete_backup(identifier: str):
        try:
            backups.remove(identifier)
            return {"deleted": True}
        except BackupBusy as exc:
            raise HTTPException(409, str(exc))
        except ValueError:
            raise HTTPException(404, "Backup inexistente")
        except OSError:
            raise HTTPException(503, "Não foi possível excluir o backup")

    @app.get("/api/storage")
    def storage():
        return inventory(store.root)

    @app.get("/api/results")
    def results(offset: int = 0):
        if not 0 <= offset <= 1000000:
            raise HTTPException(400, "Página inválida")
        return store.results(offset)

    @app.post("/api/results/{job_id}/purge", dependencies=[Depends(mutation)])
    def purge(job_id: str):
        try:
            store.purge_result(job_id)
            return {"deleted": True}
        except SourceBusy as exc:
            raise HTTPException(409, str(exc))
        except ValueError:
            raise HTTPException(404, "Resultado inexistente")
        except OSError:
            raise HTTPException(503, "Exclusão incompleta. Tente novamente.")

    @app.get("/api/health")
    def health():
        return store.health()

    @app.get("/api/hardware")
    def hardware():
        return {"devices": [{"id": key, "label": label} for key, label in store.devices()]}

    @app.get("/api/tokenizers")
    def tokenizers():
        return registry.list()

    @app.post("/api/tokenizers", dependencies=[Depends(mutation)], status_code=201)
    async def register_tokenizer(request: Request):
        raw = bytearray()
        async for chunk in request.stream():
            if len(raw) + len(chunk) > TOKENIZER_LIMIT:
                raise HTTPException(413, "Limite de 32 MiB por tokenizer")
            raw.extend(chunk)
        try:
            require_space(registry.folder, len(raw))
            identifier = await run_in_threadpool(registry.register, bytes(raw))
            return {"id": identifier}
        except LowDiskSpace as exc:
            raise HTTPException(507, str(exc))
        except (OSError, ValueError):
            raise HTTPException(400, "Tokenizer JSON incompatível")

    @app.get("/api/categories")
    def categories():
        return CATEGORIES

    @app.get("/api/files")
    def files(folder: str = "."):
        try:
            return {"folder": folder, "entries": store.browse(folder)}
        except (OSError, ValueError):
            raise HTTPException(400, "Pasta inválida")

    @app.post("/api/folders", dependencies=[Depends(mutation)], status_code=201)
    def folder(body: FolderRequest):
        try:
            parent = store.input_path(body.parent, directory=True)
            path = parent / safe_name(body.name)
            path.mkdir(mode=0o700)
            return {"path": path.relative_to(store.inputs).as_posix()}
        except FileExistsError:
            raise HTTPException(409, "Pasta já existe")
        except (OSError, ValueError):
            raise HTTPException(400, "Pasta inválida")

    @app.post("/api/upload", dependencies=[Depends(mutation)], status_code=201)
    async def upload(request: Request, filename: str, folder: str = "."):
        temporary = None
        try:
            parent = store.input_path(folder, directory=True)
            name = safe_name(filename)
            if Path(name).suffix.lower() not in SUPPORTED:
                raise HTTPException(415, "Formato não suportado")
            length = request.headers.get("content-length")
            if length and int(length) > MAX_UPLOAD:
                raise HTTPException(413, "Limite de 64 MiB por arquivo")
            require_space(parent, int(length) if length else 0)
            target = parent / name
            temporary = parent / f".{uuid4().hex}.upload"
            size = 0
            with temporary.open("xb") as stream:
                async for chunk in request.stream():
                    size += len(chunk)
                    if size > MAX_UPLOAD:
                        raise HTTPException(413, "Limite de 64 MiB por arquivo")
                    require_space(parent, len(chunk))
                    await run_in_threadpool(stream.write, chunk)
            if not size:
                raise HTTPException(400, "Arquivo vazio")
            # Publicação atômica sem sobrescrever outro arquivo.
            os.link(temporary, target)
            return {"path": target.relative_to(store.inputs).as_posix(), "bytes": size}
        except LowDiskSpace as exc:
            raise HTTPException(507, str(exc))
        except FileExistsError:
            raise HTTPException(409, "Arquivo já existe")
        except (OSError, ValueError):
            raise HTTPException(400, "Não foi possível salvar")
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

    @app.get("/api/library")
    def library(folder: str = ".", offset: int = 0):
        if not 0 <= offset <= 1000000:
            raise HTTPException(400, "Página inválida")
        try:
            return page_documents(store, folder, offset)
        except (OSError, ValueError):
            raise HTTPException(400, "Pasta inválida")

    @app.get("/api/library/document")
    def document(path: str):
        try:
            value = read_document(store, path)
            return {key: value[key] for key in ("title", "category", "origin", "text",
                                                "cleaned_records", "revision") if key in value}
        except (OSError, ValueError):
            raise HTTPException(404, "Documento da biblioteca indisponível")

    @app.post("/api/library/preview", dependencies=[Depends(mutation)])
    def preview(body: PreviewRequest):
        try:
            return preview_text(body.text, body.category)
        except PreviewBusy:
            raise HTTPException(429, "Outra prévia em processamento; tente novamente")
        except ValueError:
            raise HTTPException(400, "Texto inválido, sem conteúdo útil ou acima do limite")

    @app.post("/api/texts", dependencies=[Depends(mutation)], status_code=201)
    def text(body: TextRequest):
        try:
            require_space(store.input_path(body.folder, directory=True), 16 * 1024 * 1024)
            path = create_document(store, **body.model_dump())
            return {"path": path}
        except PreviewBusy:
            raise HTTPException(429, "Outra prévia em processamento; tente novamente")
        except LowDiskSpace as exc:
            raise HTTPException(507, str(exc))
        except (OSError, ValueError):
            raise HTTPException(400, "Texto ou pasta inválidos")

    @app.put("/api/library/document", dependencies=[Depends(mutation)])
    def edit(path: str, body: EditTextRequest):
        try:
            require_space(store.input_path(path).parent, 16 * 1024 * 1024)
            revision = update_document(store, path, **body.model_dump(exclude={"folder"}))
            return {"path": path, "revision": revision}
        except (SourceBusy, RevisionConflict) as exc:
            raise HTTPException(409, str(exc))
        except LowDiskSpace as exc:
            raise HTTPException(507, str(exc))
        except PreviewBusy:
            raise HTTPException(429, "Outra prévia em processamento; tente novamente")
        except (OSError, ValueError):
            raise HTTPException(400, "Texto ou documento inválido")

    @app.post("/api/library/delete", dependencies=[Depends(mutation)])
    def delete(path: str, body: DeleteTextRequest):
        try:
            remove_document(store, path, body.revision)
            return {"deleted": True}
        except (SourceBusy, RevisionConflict) as exc:
            raise HTTPException(409, str(exc))
        except (OSError, ValueError):
            raise HTTPException(400, "Documento inválido")

    @app.post("/api/jobs", dependencies=[Depends(mutation)], status_code=202)
    def job(body: JobRequest):
        try:
            if body.category not in CATEGORIES:
                raise ValueError("Categoria inválida")
            if body.advanced and body.device not in dict(store.devices()):
                raise ValueError("Dispositivo indisponível")
            if body.profile == "tokens":
                registry.verified_path(body.tokenizer_id)
            elif body.tokenizer_id is not None:
                raise ValueError("Tokenizer só é aceito no perfil tokenizado")
            if body.files:
                sources = sorted({store.input_path(p).relative_to(store.inputs).as_posix() for p in body.files})
            else:
                sources = store.sources(body.folder)
            options = body.model_dump(exclude={"folder", "files"})
            job_id = store.create(sources, options)
            return {"id": job_id, "state": "queued"}
        except LowDiskSpace as exc:
            raise HTTPException(507, str(exc))
        except (OSError, ValueError):
            raise HTTPException(400, "Verifique arquivos, categoria ou capacidade da fila")

    @app.get("/api/jobs")
    def jobs():
        return store.list()

    @app.get("/api/jobs/{job_id}")
    def status(job_id: str):
        job = store.get(job_id)
        if not job:
            raise HTTPException(404, "Tarefa inexistente")
        return job

    @app.post("/api/jobs/{job_id}/cancel", dependencies=[Depends(mutation)])
    def cancel(job_id: str):
        if not store.cancel(job_id):
            raise HTTPException(409, "Tarefa inexistente ou já encerrada")
        return {"requested": True}

    @app.get("/api/jobs/{job_id}/download/{filename}")
    def download(job_id: str, filename: str):
        job = store.get(job_id)
        if not job or job["state"] != "completed" or filename not in DOWNLOADS:
            raise HTTPException(404, "Arquivo indisponível")
        try:
            path = store.output_dir(job_id) / filename
            if path.is_symlink() or not path.is_file():
                raise ValueError()
            stream = path.open("rb")
        except (OSError, ValueError):
            raise HTTPException(404, "Arquivo indisponível")
        def chunks():
            with stream:
                while chunk := stream.read(1024 * 1024):
                    yield chunk
        from starlette.background import BackgroundTask
        return StreamingResponse(chunks(), media_type="application/octet-stream",
                                 headers={"Content-Disposition": f'attachment; filename="{filename}"'},
                                 background=BackgroundTask(stream.close))

    return app


def main():
    import uvicorn
    uvicorn.run("ptgtp.server:create_app", factory=True, host="127.0.0.1",
                port=int(os.environ.get("PTGTP_PORT", "8765")), access_log=False,
                limit_concurrency=32, timeout_keep_alive=5)


if __name__ == "__main__":
    main()
