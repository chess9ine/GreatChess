#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

PYTHON="${PYTHON:-.venv/bin/python}"
if [ ! -x "$PYTHON" ]; then
    PYTHON="python3"
fi

"$PYTHON" -m pip install -r requirements.txt pyinstaller pillow
"$PYTHON" tools/generate_icon.py
"$PYTHON" tools/fetch_stockfish.py
"$PYTHON" -m PyInstaller --clean --noconfirm GreatChess.spec

echo "Built: dist/GreatChess"
