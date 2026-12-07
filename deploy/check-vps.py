#!/usr/bin/env python3
"""Verifica a API local e a atividade do worker, sem exibir credenciais."""
import argparse
import base64
import json
import sys
import time
from pathlib import Path
from urllib.request import Request, build_opener, ProxyHandler


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", default="/etc/ptgtp/server.env")
    parser.add_argument("--release")
    parser.add_argument("--wait", type=int, default=0)
    args = parser.parse_args()
    try:
        settings = dict(line.split("=", 1) for line in Path(args.config).read_text().splitlines()
                        if line and not line.startswith("#") and "=" in line)
        port = int(settings.get("PTGTP_PORT", "8765"))
        if not 1 <= port <= 65535:
            raise ValueError()
        token = base64.b64encode(("admin:" + settings["PTGTP_ADMIN_PASSWORD"]).encode()).decode()
        request = Request(f"http://127.0.0.1:{port}/api/health",
                          headers={"Authorization": "Basic " + token})
    except (OSError, KeyError, ValueError):
        print("Configuração de diagnóstico inválida.", file=sys.stderr)
        return 1

    deadline = time.monotonic() + max(0, args.wait)
    opener = build_opener(ProxyHandler({}))
    while True:
        try:
            with opener.open(request, timeout=3) as response:
                status = json.loads(response.read(65536))
            worker = status.get("worker") or {}
            release = status.get("release")
            healthy = (status.get("database") == "ok"
                       and worker.get("state") in {"idle", "working"}
                       and worker.get("age_seconds", 999) <= 20
                       and worker.get("release") == release
                       and (args.release is None or release == args.release))
            if healthy:
                print("API e banco: OK | Worker: " + worker["state"]
                      + f" | Fila: {status['queued']} | Em execução: {status['running']}")
                return 0
        except (OSError, ValueError, KeyError, TypeError):
            pass
        if time.monotonic() >= deadline:
            print("API ou worker não confirmados. Consulte systemctl e journalctl.", file=sys.stderr)
            return 1
        time.sleep(1)


if __name__ == "__main__":
    sys.exit(main())
