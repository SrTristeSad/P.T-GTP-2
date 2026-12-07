#!/usr/bin/env bash
# Backup consistente da instalação padrão. Não interrompe tarefas ativas.
set -euo pipefail
umask 077
[[ "$(id -u)" == 0 && -d /run/systemd/system ]] || { echo "Use sudo em uma VPS com systemd." >&2; exit 1; }
[[ "$#" == 1 ]] || { echo "Uso: sudo bash deploy/backup-vps.sh /caminho/backup.zip" >&2; exit 1; }
SOURCE="$(cd "$(dirname "$0")" && pwd)"
DEST="$(realpath -m -- "$1")"
DATA=/var/lib/ptgtp
API=ptgtp-api.service
WORKER=ptgtp-worker.service
exec 9>/run/lock/ptgtp-deploy.lock
flock -n 9 || { echo "Outra manutenção está em andamento." >&2; exit 1; }
systemctl is-active --quiet "$API"
systemctl is-active --quiet "$WORKER"
[[ ! -e "$DATA/.maintenance" ]] || { echo "Manutenção já em andamento." >&2; exit 1; }
[[ ! -e "$DEST" && ! -L "$DEST" ]] || { echo "O arquivo de destino já existe." >&2; exit 1; }
api_paused=0
worker_paused=0
cleanup() {
  rc=$?
  trap - EXIT
  set +e
  if [[ "$worker_paused" == 1 ]]; then systemctl start "$WORKER" || rc=1; fi
  if [[ "$api_paused" == 1 ]]; then systemctl start "$API" || rc=1; fi
  exit "$rc"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
api_paused=1
systemctl stop "$API"
python3 - "$DATA/jobs.sqlite" <<'PY'
import sqlite3, sys
from pathlib import Path
from contextlib import closing
with closing(sqlite3.connect(Path(sys.argv[1]).as_uri() + "?mode=ro", uri=True)) as db:
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='web_backups'").fetchone():
        if db.execute("SELECT 1 FROM web_backups WHERE state IN ('queued','running') LIMIT 1").fetchone():
            raise SystemExit("Existe backup web pendente ou em execução. Aguarde sua conclusão.")
    if db.execute("SELECT count(*) FROM jobs WHERE state IN ('queued','running')").fetchone()[0]:
        raise SystemExit("Há tarefas ativas. Backup recusado; aguarde a fila terminar.")
PY
worker_paused=1
systemctl stop "$WORKER"
python3 "$SOURCE/backup_data.py" create "$DEST"
python3 "$SOURCE/backup_data.py" verify "$DEST"
echo "Backup portátil: $DEST"
