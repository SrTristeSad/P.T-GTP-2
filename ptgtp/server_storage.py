"""Controle preventivo de espaço e inventário limitado de armazenamento."""
import os
import shutil
import stat
import time
from pathlib import Path

DEFAULT_RESERVE = 256 * 1024 * 1024
ARTIFACTS = ("train.jsonl", "validation.jsonl", "quality.jsonl", "train.manifest.json")


class LowDiskSpace(OSError):
    """Espaço insuficiente para continuar com segurança."""


def reserve_bytes():
    try:
        mib = int(os.environ.get("PTGTP_MIN_FREE_MIB", "256"))
    except ValueError as exc:
        raise ValueError("PTGTP_MIN_FREE_MIB deve ser inteiro") from exc
    if not 32 <= mib <= 1048576:
        raise ValueError("PTGTP_MIN_FREE_MIB deve estar entre 32 e 1048576")
    return mib * 1024 * 1024


def require_space(path, incoming=0):
    if shutil.disk_usage(path).free < reserve_bytes() + max(0, incoming):
        raise LowDiskSpace("Espaço livre insuficiente. Libere armazenamento antes de continuar.")


def inventory(root, *, max_entries=50000, seconds=2):
    """Tamanho lógico dos arquivos; não segue links, nem promete contagem completa."""
    root = Path(root)
    usage = shutil.disk_usage(root)
    totals = {}
    remaining = max_entries
    deadline = time.monotonic() + seconds
    complete = True
    def scan_error(_exc):
        nonlocal complete
        complete = False

    for name in ("inputs", "outputs", "tokenizers", "scratch", "backups"):
        base = root / name
        size, files = 0, 0
        if base.is_dir() and not base.is_symlink():
            for current, dirs, names in os.walk(base, followlinks=False, onerror=scan_error):
                dirs[:] = [d for d in dirs if not (Path(current) / d).is_symlink()]
                remaining -= 1 + len(dirs)
                if remaining <= 0 or time.monotonic() > deadline:
                    complete = False
                    break
                for filename in names:
                    remaining -= 1
                    if remaining <= 0 or time.monotonic() > deadline:
                        complete = False
                        break
                    try:
                        item = (Path(current) / filename).lstat()
                    except OSError:
                        complete = False
                        continue
                    if stat.S_ISREG(item.st_mode):
                        size += item.st_size
                        files += 1
                if remaining <= 0 or time.monotonic() > deadline:
                    break
        totals[name] = {"bytes": size, "files": files}
    volumes = {}
    for name in totals:
        base = root / name
        if base.is_dir() and not base.is_symlink():
            volume = shutil.disk_usage(base)
            volumes[name] = volume.free
    return {"total_bytes": usage.total, "used_bytes": usage.used, "free_bytes": usage.free,
            "reserve_bytes": reserve_bytes(), "low_space": min([usage.free, *volumes.values()]) < reserve_bytes(),
            "area_free_bytes": volumes,
            "areas": totals, "complete": complete}


def artifact_sizes(folder):
    result = {}
    for name in ARTIFACTS:
        try:
            info = (folder / name).lstat()
            if stat.S_ISREG(info.st_mode):
                result[name] = info.st_size
        except FileNotFoundError:
            continue
    return result
