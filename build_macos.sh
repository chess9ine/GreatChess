#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

PYTHON="${PYTHON:-python3}"
"$PYTHON" -m pip install -r requirements.txt pyinstaller pillow
"$PYTHON" tools/generate_icon.py
"$PYTHON" tools/fetch_stockfish.py macos-universal
"$PYTHON" -m PyInstaller --clean --noconfirm GreatChess.spec

echo "Built: dist/GreatChess.app"
