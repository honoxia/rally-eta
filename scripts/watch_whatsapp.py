"""Run from the repository root using .venv/bin/python scripts/watch_whatsapp.py."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'Rally Eta v2' / 'faz2'))

from src.timing_watch.server import main

if __name__ == '__main__':
    main()
