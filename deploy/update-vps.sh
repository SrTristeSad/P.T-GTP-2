#!/usr/bin/env bash
# Atualização conservadora: release isolada, backup offline e reversão do código.
set -euo pipefail
umask 077

if [[ "$(id -u)" != 0 || ! -d /run/systemd/system ]]; then
  echo "Execute com sudo em Debian/Ubuntu com systemd." >&2
  exit 1
fi
SOURCE="$(cd "$(dirname "$0")/.." && pwd)"
APP=/opt/ptgtp
DATA=/var/lib/ptgtp
CONFIG=/etc/ptgtp
API=ptgtp-api.service
WORKER=ptgtp-worker.service
API_DROP="/etc/systemd/system/$API.d"
WORKER_DROP="/etc/systemd/system/$WORKER.d"
DROP=90-ptgtp-release.conf

exec 9>/run/lock/ptgtp-deploy.lock
flock -n 9 || { echo "Outra instalação/atualização está em andamento." >&2; exit 1; }
[[ -f "$CONFIG/server.env" && -f "$DATA/jobs.sqlite" ]] || {
  echo "Instalação inicial não encontrada." >&2; exit 1;
}
systemctl is-active --quiet "$API"
systemctl is-active --quiet "$WORKER"

install -d -m 0755 -o root -g root "$APP/releases"
install -d -m 0700 -o root -g root "$APP/backups"
release="$(mktemp -d "$APP/releases/release-$(date -u +%Y%m%dT%H%M%S)-XXXXXX")"
release_id="$(basename "$release")"
scratch="$(mktemp -d "$APP/backups/.upgrade-XXXXXX")"
backup="$APP/backups/$release_id.zip"
api_paused=0
worker_paused=0
switched=0
success=0
maintenance=0

cleanup() {
  rc=$?
  trap - EXIT
  set +e
  if [[ "$success" != 1 ]]; then
    if [[ "$switched" == 1 ]]; then
      systemctl stop "$API" "$WORKER" || rc=1
      for kind in api worker; do
        if [[ "$kind" == api ]]; then dir="$API_DROP"; else dir="$WORKER_DROP"; fi
        if [[ -f "$scratch/$kind.conf" ]]; then
          cp -p "$scratch/$kind.conf" "$dir/$DROP" || rc=1
        else
          rm -f "$dir/$DROP" || rc=1
        fi
      done
      systemctl daemon-reload || rc=1
      systemctl reset-failed "$API" "$WORKER" || true
    fi
    if [[ "$maintenance" == 1 ]]; then rm -f "$DATA/.maintenance"; fi
    if [[ "$worker_paused" == 1 ]]; then systemctl start "$WORKER" || rc=1; fi
    if [[ "$api_paused" == 1 ]]; then systemctl start "$API" || rc=1; fi
    echo "Atualização não concluída. Verifique os serviços anteriores e os logs." >&2
    # Preserve a release e o backup para diagnóstico, sem restaurar dados automaticamente.
  fi
  if [[ "$success" == 1 ]]; then
    rm -rf -- "$scratch"
  else
    echo "Arquivos auxiliares da atualização preservados em: $scratch" >&2
  fi
  exit "$rc"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

# Instalar antes de interromper o serviço. Caminhos do venv nunca mudam.
chmod 0755 "$release"
(
  umask 022
  python3 -m venv "$release/venv"
  "$release/venv/bin/python" -m pip install --upgrade pip
  "$release/venv/bin/python" -m pip install "torch>=2.2,<3" --index-url https://download.pytorch.org/whl/cpu
  "$release/venv/bin/python" -m pip install "$SOURCE[server]"
)
runuser -u ptgtp -- "$release/venv/bin/python" -I -c 'from ptgtp.server import ASSETS; from ptgtp.neural import torch_model; assert (ASSETS / "index.html").is_file(); torch_model("cpu")'

# Fechar admissão de tarefas antes de verificar a fila.
api_paused=1
systemctl stop "$API"
python3 - "$DATA/jobs.sqlite" <<'PY'
import sqlite3, sys
from pathlib import Path
with sqlite3.connect(Path(sys.argv[1]).as_uri() + "?mode=ro", uri=True) as db:
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='web_backups'").fetchone():
        if db.execute("SELECT 1 FROM web_backups WHERE state IN ('queued','running') LIMIT 1").fetchone():
            raise SystemExit("Existe backup web pendente ou em execução. Aguarde sua conclusão.")
    count = db.execute("SELECT count(*) FROM jobs WHERE state IN ('queued','running')").fetchone()[0]
if count:
    raise SystemExit("Existem tarefas pendentes ou em execução. Atualização cancelada sem interromper o worker.")
PY
worker_paused=1
systemctl stop "$WORKER"
[[ ! -e "$DATA/.maintenance" ]] || { echo "Marcador de manutenção preexistente; verifique a instalação." >&2; exit 1; }
( set -o noclobber; : >"$DATA/.maintenance" )
maintenance=1

# Backup consistente da instalação parada. Inclui originais, resultados e senha.
python3 "$SOURCE/deploy/backup_data.py" create "$backup"
python3 "$SOURCE/deploy/backup_data.py" verify "$backup"
echo "Backup privado: $backup"

install -d -m 0755 "$API_DROP" "$WORKER_DROP"
if [[ -f "$API_DROP/$DROP" ]]; then cp -p "$API_DROP/$DROP" "$scratch/api.conf"; fi
if [[ -f "$WORKER_DROP/$DROP" ]]; then cp -p "$WORKER_DROP/$DROP" "$scratch/worker.conf"; fi
switched=1
for kind in api worker; do
  if [[ "$kind" == api ]]; then dir="$API_DROP"; module=ptgtp.server; else dir="$WORKER_DROP"; module=ptgtp.server_worker; fi
  printf '[Service]\nEnvironment=PTGTP_RELEASE=%s\nExecStart=\nExecStart=%s/venv/bin/python -m %s\n' "$release_id" "$release" "$module" >"$scratch/$kind.new"
  install -m 0644 "$scratch/$kind.new" "$dir/$DROP"
done
systemctl daemon-reload
systemctl start "$WORKER" "$API"
python3 "$SOURCE/deploy/check-vps.py" --release "$release_id" --wait 45
systemctl is-active --quiet "$WORKER"
systemctl is-active --quiet "$API"
rm -f "$DATA/.maintenance"
maintenance=0
success=1
echo "Atualização concluída: $release_id"
echo "Os dados e a senha foram preservados. Releases anteriores continuam em disco."
