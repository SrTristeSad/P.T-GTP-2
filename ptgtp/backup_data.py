#!/usr/bin/env python3
"""Formato portátil de backup do Studio. Uso administrativo, com serviços parados."""
import argparse
import hashlib
import json
import os
import re
import shutil
import sqlite3
import stat
import sys
import tempfile
import zipfile
from contextlib import closing
from pathlib import Path, PurePosixPath

FORMAT = "ptgtp-backup-v1"
AREAS = ("inputs", "outputs", "tokenizers")
CONFIG = "config/server.env"
DATABASE = "data/jobs.sqlite"
MANIFEST = "manifest.json"
MAX_ENTRIES = 200000
MAX_MANIFEST = 64 * 1024 * 1024
CHUNK = 1024 * 1024
RESERVE = 256 * 1024 * 1024


def config_bytes(raw):
    if len(raw) > 8192:
        raise ValueError("Configuração muito grande")
    settings = {}
    for line in raw.decode("ascii").splitlines():
        if not line or line.startswith("#"):
            continue
        key, sep, value = line.partition("=")
        if not sep or key in settings or key not in {
                "PTGTP_DATA_DIR", "PTGTP_ADMIN_PASSWORD", "PTGTP_PORT", "PTGTP_MIN_FREE_MIB"}:
            raise ValueError("Configuração personalizada não suportada; revise manualmente")
        settings[key] = value
    if settings.get("PTGTP_DATA_DIR") != "/var/lib/ptgtp":
        raise ValueError("Diretório de dados não padrão")
    if not re.fullmatch(r"[A-Za-z0-9_-]{24,256}", settings.get("PTGTP_ADMIN_PASSWORD", "")):
        raise ValueError("Senha fora do formato portátil; revise manualmente")
    for key, low, high in (("PTGTP_PORT", 1, 65535), ("PTGTP_MIN_FREE_MIB", 32, 1048576)):
        if key in settings and (not re.fullmatch(r"[0-9]{1,7}", settings[key])
                                or not low <= int(settings[key]) <= high):
            raise ValueError("Configuração numérica inválida")
    return "".join(f"{key}={value}\n" for key, value in settings.items()).encode("ascii")


def valid_name(name, directory=False):
    if not isinstance(name, str) or len(name) > 2048 or "\\" in name or ":" in name:
        raise ValueError("Caminho inválido no backup")
    parts = name.split("/")
    if any(not p or p.startswith(".") or any(ord(c) < 32 for c in p) for p in parts):
        raise ValueError("Caminho inválido no backup")
    if name in (DATABASE, CONFIG) and not directory:
        return
    if len(parts) < 2 or parts[0] != "data" or parts[1] not in AREAS:
        raise ValueError("Área não autorizada no backup")
    if len(parts) == 2 and not directory:
        raise ValueError("Área deve ser diretório")


def check_db(path):
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        if db.execute("PRAGMA quick_check").fetchone() != ("ok",):
            raise ValueError("Banco SQLite inválido")
        columns = {r[1] for r in db.execute("PRAGMA table_info(jobs)")}
        if not {"id", "state", "sources", "options", "report", "cancel", "created", "done", "total", "error"} <= columns:
            raise ValueError("Esquema de tarefas incompatível")
        if db.execute("SELECT count(*) FROM jobs WHERE state IN ('queued','running')").fetchone()[0]:
            raise ValueError("Existem tarefas ativas; aguarde a fila terminar")


def snapshot_database(source, target):
    if source.is_symlink() or not source.is_file():
        raise ValueError("Banco de origem inválido")
    if shutil.disk_usage(target.parent).free < source.stat().st_size + RESERVE:
        raise OSError("Espaço insuficiente para copiar SQLite")
    with closing(sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)) as original:
        with closing(sqlite3.connect(target)) as copied:
            original.backup(copied)
            copied.execute("PRAGMA journal_mode=DELETE")
            # Backups do painel não são transportados dentro de outro backup.
            copied.execute("DROP TABLE IF EXISTS web_backups")
            copied.commit()
    check_db(target)


def create(root, config, destination, *, checkpoint=None):
    root, config, destination = Path(root), Path(config), Path(destination)
    if not root.is_dir() or root.is_symlink() or config.is_symlink() or not config.is_file():
        raise ValueError("Instalação inválida")
    if destination.resolve().is_relative_to(root.resolve()) and destination.parent.resolve() != (root / "backups").resolve():
        raise ValueError("Backup deve ficar fora das fontes ou na pasta privada backups")
    if destination.exists() or destination.is_symlink():
        raise FileExistsError("Backup de destino já existe")
    with config.open("rb") as stream:
        config_raw = config_bytes(stream.read(8193))
    manifest = {"format": FORMAT, "files": {}, "directories": []}
    parent = destination.parent
    with tempfile.TemporaryDirectory(prefix=".ptgtp-backup-", dir=parent) as staging:
        stage = Path(staging)
        database = stage / "jobs.sqlite"
        snapshot_database(root / "jobs.sqlite", database)
        temporary = stage / "archive.zip"
        with zipfile.ZipFile(temporary, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=3) as archive:
            def add(name, stream):
                valid_name(name)
                if len(manifest["files"]) + len(manifest["directories"]) >= MAX_ENTRIES:
                    raise ValueError("Backup excede o limite de entradas")
                digest, size = hashlib.sha256(), 0
                with archive.open(name, "w", force_zip64=True) as output:
                    while chunk := stream.read(CHUNK):
                        if checkpoint:
                            checkpoint()
                        if shutil.disk_usage(stage).free < RESERVE + len(chunk):
                            raise OSError("Espaço insuficiente para backup")
                        digest.update(chunk)
                        size += len(chunk)
                        output.write(chunk)
                manifest["files"][name] = {"bytes": size, "sha256": digest.hexdigest()}

            from io import BytesIO
            add(CONFIG, BytesIO(config_raw))
            with database.open("rb") as stream:
                add(DATABASE, stream)
            def fail_walk(exc):
                raise exc

            for area in AREAS:
                base = root / area
                if not base.exists() and not base.is_symlink():
                    continue
                if base.is_symlink() or not base.is_dir():
                    raise ValueError("Área inválida")
                for current, dirs, names in os.walk(base, followlinks=False, onerror=fail_walk):
                    folder = Path(current)
                    dirs[:] = sorted(d for d in dirs if not d.startswith("."))
                    for d in dirs:
                        if (folder / d).is_symlink():
                            raise ValueError("Link simbólico na área de dados")
                    directory = "data/" + folder.relative_to(root).as_posix()
                    valid_name(directory, True)
                    if len(manifest["files"]) + len(manifest["directories"]) >= MAX_ENTRIES:
                        raise ValueError("Backup excede o limite de entradas")
                    manifest["directories"].append(directory)
                    for name in sorted(names):
                        if name.startswith("."):
                            continue
                        path = folder / name
                        if not stat.S_ISREG(path.lstat().st_mode):
                            raise ValueError("Arquivo especial na área de dados")
                        with path.open("rb") as stream:
                            add("data/" + path.relative_to(root).as_posix(), stream)
            encoded = json.dumps(manifest, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            if len(encoded) > MAX_MANIFEST:
                raise ValueError("Manifesto excede o limite")
            archive.writestr(MANIFEST, encoded)
        os.chmod(temporary, 0o600)
        os.link(temporary, destination)


def inspect(archive):
    entries = archive.infolist()
    if len(entries) > MAX_ENTRIES + 1:
        raise ValueError("Muitas entradas no backup")
    names = {info.filename: info for info in entries}
    if len(names) != len(entries) or MANIFEST not in names:
        raise ValueError("Entradas duplicadas ou manifesto ausente")
    for info in entries:
        mode = info.external_attr >> 16
        if info.is_dir() or stat.S_IFMT(mode) not in (0, stat.S_IFREG) or info.flag_bits & 1:
            raise ValueError("Tipo de entrada não autorizado")
        if info.filename != MANIFEST:
            valid_name(info.filename)
    if names[MANIFEST].file_size > MAX_MANIFEST:
        raise ValueError("Manifesto muito grande")
    manifest = json.loads(archive.read(MANIFEST))
    if not isinstance(manifest, dict) or manifest.get("format") != FORMAT:
        raise ValueError("Formato de backup incompatível")
    files, directories = manifest.get("files"), manifest.get("directories")
    if not isinstance(files, dict) or not isinstance(directories, list) or len(files) + len(directories) > MAX_ENTRIES:
        raise ValueError("Manifesto inválido")
    if set(names) != set(files) | {MANIFEST} or not {CONFIG, DATABASE} <= set(files):
        raise ValueError("Manifesto não corresponde aos arquivos")
    if names[CONFIG].file_size > 8192:
        raise ValueError("Configuração muito grande")
    seen = set()
    for directory in directories:
        valid_name(directory, True)
        if directory in seen or directory in files:
            raise ValueError("Diretório duplicado ou conflitante")
        seen.add(directory)
    total = 0
    for name, meta in files.items():
        if not isinstance(meta, dict) or type(meta.get("bytes")) is not int or meta["bytes"] != names[name].file_size:
            raise ValueError("Tamanho divergente")
        if not isinstance(meta.get("sha256"), str) or not re.fullmatch(r"[a-f0-9]{64}", meta["sha256"]):
            raise ValueError("Hash inválido")
        if any(str(p) in files for p in PurePosixPath(name).parents):
            raise ValueError("Conflito entre arquivo e diretório")
        total += meta["bytes"]
    for directory in seen:
        if any(str(p) in files for p in PurePosixPath(directory).parents):
            raise ValueError("Conflito entre arquivo e diretório")
    return files, directories, total


def verify_or_extract(source, stage=None, *, checkpoint=None):
    with zipfile.ZipFile(source, "r") as archive:
        files, directories, total = inspect(archive)
        config_bytes(archive.read(CONFIG))
        if stage is not None:
            stage = Path(stage)
            if stage.is_symlink() or not stage.is_dir() or any(stage.iterdir()):
                raise ValueError("Área de restauração deve estar vazia e privada")
            if shutil.disk_usage(stage).free < total + RESERVE:
                raise OSError("Espaço insuficiente para restauração")
            for directory in directories:
                (stage / directory).mkdir(mode=0o700, parents=True, exist_ok=True)
        for name, meta in files.items():
            digest, size = hashlib.sha256(), 0
            output = None
            try:
                if stage is not None:
                    target = stage / name
                    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                    output = target.open("xb")
                with archive.open(name) as stream:
                    while chunk := stream.read(CHUNK):
                        if checkpoint:
                            checkpoint()
                        size += len(chunk)
                        if size > meta["bytes"]:
                            raise ValueError("Tamanho real divergente")
                        digest.update(chunk)
                        if output:
                            if shutil.disk_usage(stage).free < RESERVE + len(chunk):
                                raise OSError("Espaço insuficiente para restauração")
                            output.write(chunk)
                if size != meta["bytes"] or digest.hexdigest() != meta["sha256"]:
                    raise ValueError("Integridade do backup inválida")
            finally:
                if output:
                    output.close()
        if stage is not None:
            check_db(stage / DATABASE)
            # Reescrever somente chaves e valores validados; nunca executar o texto do arquivo.
            config_path = stage / CONFIG
            config_path.write_bytes(config_bytes(config_path.read_bytes()))
            with closing(sqlite3.connect(stage / DATABASE)) as db:
                with db:
                    for table in ("worker_health", "worker_devices"):
                        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone():
                            db.execute(f"DELETE FROM {table}")
        return {"files": len(files), "bytes": total}


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="action", required=True)
    make = sub.add_parser("create")
    make.add_argument("archive", type=Path)
    make.add_argument("--data", type=Path, default=Path("/var/lib/ptgtp"))
    make.add_argument("--config", type=Path, default=Path("/etc/ptgtp/server.env"))
    for name in ("verify", "extract"):
        command = sub.add_parser(name)
        command.add_argument("archive", type=Path)
        if name == "extract":
            command.add_argument("stage", type=Path)
    args = parser.parse_args()
    try:
        if args.action == "create":
            create(args.data, args.config, args.archive)
            print("Backup criado e protegido por permissões locais.")
        else:
            result = verify_or_extract(args.archive, getattr(args, "stage", None))
            print(f"Integridade verificada: {result['files']} arquivos, {result['bytes']} bytes.")
        return 0
    except (OSError, ValueError, TypeError, KeyError, sqlite3.Error, zipfile.BadZipFile, RuntimeError):
        print("Backup inválido ou operação não concluída. Verifique formato, espaço, permissões e fila.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
