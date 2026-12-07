#!/usr/bin/env bash
# Instalação inicial Debian/Ubuntu com systemd. Não abre portas públicas.
set -euo pipefail
umask 077

if [[ "$(id -u)" != 0 ]]; then
  echo "Execute com sudo: sudo bash deploy/install-vps.sh" >&2
  exit 1
fi
if [[ ! -d /run/systemd/system ]] || ! command -v apt-get >/dev/null; then
  echo "Instalador destinado a Debian/Ubuntu com systemd." >&2
  exit 1
fi

exec 9>/run/lock/ptgtp-deploy.lock
flock -n 9 || { echo "Outra instalação/atualização está em andamento." >&2; exit 1; }

SOURCE="$(cd "$(dirname "$0")/.." && pwd)"
APP=/opt/ptgtp
DATA=/var/lib/ptgtp
CONFIG=/etc/ptgtp

apt-get update
apt-get install -y python3 python3-venv ca-certificates
python3 -c 'import sys; assert sys.version_info >= (3,10), "Python 3.10+ necessário"'

if ! id ptgtp >/dev/null 2>&1; then
  useradd --system --user-group --home-dir "$DATA" --shell /usr/sbin/nologin ptgtp
fi
install -d -m 0755 -o root -g root "$APP"
install -d -m 0700 -o ptgtp -g ptgtp "$DATA"
install -d -m 0700 -o root -g root "$CONFIG"

if [[ -f /etc/systemd/system/ptgtp-api.service || -f /etc/systemd/system/ptgtp-worker.service ]]; then
  echo "Instalação existente: faça backup dos dados e use o procedimento manual de atualização." >&2
  exit 1
fi
(
  umask 022
  python3 -m venv "$APP/venv"
  "$APP/venv/bin/python" -m pip install --upgrade pip
  "$APP/venv/bin/python" -m pip install "torch>=2.2,<3" --index-url https://download.pytorch.org/whl/cpu
  "$APP/venv/bin/python" -m pip install "$SOURCE[server]"
)

if [[ ! -e "$CONFIG/server.env" ]]; then
  python3 - "$CONFIG/server.env" <<'PY'
import secrets, sys
from pathlib import Path
with Path(sys.argv[1]).open("x") as f:
    f.write("PTGTP_DATA_DIR=/var/lib/ptgtp\n")
    f.write("PTGTP_ADMIN_PASSWORD=" + secrets.token_urlsafe(32) + "\n")
PY
fi
chmod 0600 "$CONFIG/server.env"

cat >/etc/systemd/system/ptgtp-api.service <<'UNIT'
[Unit]
Description=P.T-GTP-2 Studio API
After=network.target

[Service]
Type=simple
User=ptgtp
Group=ptgtp
WorkingDirectory=/var/lib/ptgtp
EnvironmentFile=/etc/ptgtp/server.env
ExecStart=/opt/ptgtp/venv/bin/ptgtp-server
Restart=on-failure
UMask=0077
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
ReadWritePaths=/var/lib/ptgtp

[Install]
WantedBy=multi-user.target
UNIT

cat >/etc/systemd/system/ptgtp-worker.service <<'UNIT'
[Unit]
Description=P.T-GTP-2 Studio Worker
After=network.target

[Service]
Type=simple
User=ptgtp
Group=ptgtp
WorkingDirectory=/var/lib/ptgtp
Environment=PTGTP_DATA_DIR=/var/lib/ptgtp
ExecStart=/opt/ptgtp/venv/bin/ptgtp-worker
Restart=on-failure
TimeoutStopSec=90
UMask=0077
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
ReadWritePaths=/var/lib/ptgtp

[Install]
WantedBy=multi-user.target
UNIT

systemctl daemon-reload
systemctl enable --now ptgtp-api.service ptgtp-worker.service
python3 "$SOURCE/deploy/check-vps.py" --wait 45
systemctl is-active ptgtp-api.service ptgtp-worker.service
echo "Studio instalado em 127.0.0.1:8765 (não exposto à internet)."
echo "Usuário: admin. Senha em $CONFIG/server.env (acesso root)."
echo "Use túnel SSH ou configure proxy reverso HTTPS antes de publicar."
