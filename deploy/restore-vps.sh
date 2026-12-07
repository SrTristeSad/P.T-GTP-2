#!/usr/bin/env bash
# Restaura apenas em instalação padrão; mantém cópia anterior.
set -euo pipefail
umask 077
[[ "$(id -u)" == 0 && -d /run/systemd/system ]] || { echo "Use sudo em uma VPS com systemd." >&2; exit 1; }
[[ "$#" == 2 && "$2" == "--replace" ]] || {
  echo "Uso: sudo bash deploy/restore-vps.sh /caminho/backup.zip --replace" >&2
  echo "A opção --replace confirma a substituição dos dados e senha atuais." >&2
  exit 1
}
SOURCE="$(cd "$(dirname "$0")" && pwd)"
ARCHIVE="$(realpath -- "$1")"
DATA=/var/lib/ptgtp
CONFIG=/etc/ptgtp/server.env
API=ptgtp-api.service
WORKER=ptgtp-worker.service
exec 9>/run/lock/ptgtp-deploy.lock
flock -n 9 || { echo "Outra manutenção está em andamento." >&2; exit 1; }
[[ -d "$DATA" && ! -L "$DATA" && -f "$CONFIG" && ! -L "$CONFIG" ]] || { echo "Instale o Studio primeiro." >&2; exit 1; }
[[ ! -e "$DATA/.maintenance" ]] || { echo "Manutenção já em andamento." >&2; exit 1; }
systemctl is-active --quiet "$API"
systemctl is-active --quiet "$WORKER"
stage="$(mktemp -d /var/lib/.ptgtp-restore-XXXXXX)"
config_stage="$(mktemp -d /etc/ptgtp/.restore-XXXXXX)"
suffix="$(date -u +%Y%m%dT%H%M%S)-$(basename "$stage")"
previous="/var/lib/ptgtp.previous-$suffix"
previous_config="/etc/ptgtp/server.env.previous-$suffix"
api_paused=0
worker_paused=0
moved_old=0
moved_new=0
changed_config=0
success=0
cleanup() {
  rc=$?
  trap - EXIT
  set +e
  if [[ "$success" != 1 ]]; then
    if [[ "$moved_new" == 1 || "$changed_config" == 1 ]]; then
      if ! systemctl stop "$API" "$WORKER"; then
        echo "Não foi possível parar os serviços; recuperação manual necessária." >&2
        exit 1
      fi
    fi
    if [[ "$moved_new" == 1 ]]; then
      mv -T -- "$DATA" "$stage/failed-data" || { echo "Recuperação manual: $previous" >&2; exit 1; }
    fi
    if [[ "$moved_old" == 1 ]]; then
      mv -T -- "$previous" "$DATA" || { echo "Recuperação manual: $previous" >&2; exit 1; }
    fi
    if [[ "$changed_config" == 1 ]]; then
      cp -p -- "$previous_config" "$CONFIG" || { echo "Recupere $previous_config manualmente." >&2; exit 1; }
    fi
    if [[ "$worker_paused" == 1 ]]; then systemctl start "$WORKER" || rc=1; fi
    if [[ "$api_paused" == 1 ]]; then systemctl start "$API" || rc=1; fi
    echo "Restauração não concluída. Dados auxiliares preservados: $stage e $config_stage" >&2
  else
    rm -rf -- "$stage" "$config_stage"
  fi
  exit "$rc"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

# Extrair e verificar antes de parar a instalação existente.
python3 "$SOURCE/backup_data.py" extract "$ARCHIVE" "$stage"
for area in inputs outputs tokenizers scratch; do
  install -d -m 0700 "$stage/data/$area"
done
touch "$stage/data/.maintenance"
chown -R ptgtp:ptgtp "$stage/data"
find "$stage/data" -type d -exec chmod 0700 {} +
find "$stage/data" -type f -exec chmod 0600 {} +
install -m 0600 "$stage/config/server.env" "$config_stage/server.env"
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
        raise SystemExit("Há tarefas ativas. Restauração recusada.")
PY
worker_paused=1
systemctl stop "$WORKER"
[[ ! -e "$previous" && ! -e "$previous_config" ]]
cp -p -- "$CONFIG" "$previous_config"
mv -T -- "$DATA" "$previous"
moved_old=1
mv -T -- "$stage/data" "$DATA"
moved_new=1
changed_config=1
mv -T -- "$config_stage/server.env" "$CONFIG"
systemctl reset-failed "$API" "$WORKER" || true
systemctl start "$WORKER" "$API"
python3 "$SOURCE/check-vps.py" --wait 45
systemctl is-active --quiet "$WORKER"
systemctl is-active --quiet "$API"
rm -f -- "$DATA/.maintenance"
success=1
echo "Restauração concluída. Senha original do backup recuperada."
echo "Instalação anterior preservada: $previous"
echo "Configuração anterior: $previous_config"
