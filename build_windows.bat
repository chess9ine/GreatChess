@echo off
setlocal
cd /d "%~dp0"

python -m pip install -r requirements.txt pyinstaller pillow || goto :error
python tools\generate_icon.py || goto :error
python tools\fetch_stockfish.py windows-x86_64 || goto :error
python -m PyInstaller --clean --noconfirm GreatChess.spec || goto :error

echo Built: dist\GreatChess.exe
exit /b 0

:error
echo Build failed.
exit /b 1
