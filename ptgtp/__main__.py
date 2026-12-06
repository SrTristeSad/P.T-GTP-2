"""Interface de linha de comando."""
import argparse
import json
from pathlib import Path
from .core import prepare


def main():
    parser = argparse.ArgumentParser(description="Preparação local de datasets")
    parser.add_argument("input", type=Path, help="Arquivo ou pasta de entrada")
    parser.add_argument("output", type=Path, help="Novo arquivo JSONL")
    parser.add_argument("--field", default="text", help="Campo textual em JSON/CSV")
    parser.add_argument("--whatsapp", action="store_true", help="Interpretar TXT como exportação do WhatsApp")
    parser.add_argument("--keep-personal-data", action="store_true", help="Desativar mascaramento automático")
    args = parser.parse_args()
    try:
        result = prepare(args.input, args.output, field=args.field, whatsapp=args.whatsapp,
                         privacy=not args.keep_personal_data)
    except (OSError, ValueError) as exc:
        parser.exit(1, f"Erro: {type(exc).__name__}. Verifique os caminhos e formatos de entrada.\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
