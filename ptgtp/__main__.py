"""Interface de linha de comando."""
import argparse
import json
from pathlib import Path
from .core import prepare
from .library import CATEGORIES
from .tokenization import PROFILES
from .hardware import DeviceError


def main():
    parser = argparse.ArgumentParser(description="Preparação local de datasets")
    parser.add_argument("input", type=Path, help="Arquivo ou pasta de entrada")
    parser.add_argument("output", type=Path, help="Novo arquivo JSONL")
    parser.add_argument("--field", default="text", help="Campo textual em JSON/CSV")
    parser.add_argument("--whatsapp", action="store_true", help="Interpretar TXT como exportação do WhatsApp")
    parser.add_argument("--keep-personal-data", action="store_true", help="Desativar mascaramento automático")
    parser.add_argument("--validation-output", type=Path, help="Arquivo JSONL separado para validação")
    parser.add_argument("--validation-fraction", type=float, default=0.1, help="Fração aproximada de arquivos para validação")
    parser.add_argument("--seed", type=int, default=42, help="Semente da divisão por fonte")
    parser.add_argument("--advanced", action="store_true", help="Limpeza inteligente com PyTorch")
    parser.add_argument("--category", choices=[k for k in CATEGORIES if k != "whatsapp"], default="other")
    parser.add_argument("--batch-size", type=int, default=128)
    parser.add_argument("--near-duplicates", action="store_true", help="Remover textos quase idênticos")
    parser.add_argument("--similarity-threshold", type=float, default=0.85)
    parser.add_argument("--quality-report", type=Path, help="Relatório JSONL separado para revisão")
    parser.add_argument("--profile", choices=PROFILES, default="text")
    parser.add_argument("--tokenizer", type=Path, help="Tokenizer JSON local do modelo")
    parser.add_argument("--max-tokens", type=int, default=2048)
    parser.add_argument("--device", default="cpu", help="CPU ou dispositivo PyTorch detectado, ex.: cuda:0, xpu:0, mps")
    args = parser.parse_args()
    try:
        result = prepare(args.input, args.output, field=args.field, whatsapp=args.whatsapp,
                         privacy=not args.keep_personal_data, validation_output=args.validation_output,
                         validation_fraction=args.validation_fraction, seed=args.seed,
                         advanced=args.advanced, category=args.category, batch_size=args.batch_size,
                         near_duplicates=args.near_duplicates, similarity_threshold=args.similarity_threshold,
                         quality_report=args.quality_report, quality_neural=args.advanced,
                         profile=args.profile, tokenizer_path=args.tokenizer, max_tokens=args.max_tokens, device=args.device)
    except DeviceError as exc:
        parser.exit(1, f"Erro: {exc}\n")
    except (OSError, ValueError) as exc:
        parser.exit(1, f"Erro: {type(exc).__name__}. Verifique os caminhos e formatos de entrada.\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
