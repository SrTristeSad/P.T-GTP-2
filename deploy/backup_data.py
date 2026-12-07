#!/usr/bin/env python3
"""Entrada administrativa do formato de backup compartilhado."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ptgtp.backup_data import main

if __name__ == "__main__":
    sys.exit(main())
