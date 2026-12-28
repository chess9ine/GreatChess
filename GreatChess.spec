# -*- mode: python ; coding: utf-8 -*-
import os
import platform
import sys

is_macos = sys.platform == "darwin"
is_win = sys.platform == "win32"

ROOT = os.path.abspath(".")
mach = (platform.machine() or "").lower()

if is_win:
    sf_dir = "windows-x86_64"
    sf_name = "stockfish.exe"
    app_icon = os.path.join(ROOT, "assets", "icon.ico")
elif is_macos:
    sf_dir = "macos-universal"
    sf_name = "stockfish"
    app_icon = os.path.join(ROOT, "assets", "icon.icns")
else:
    sf_dir = "linux-arm64" if ("aarch64" in mach or "arm64" in mach) else "linux-x86_64"
    sf_name = "stockfish"
    app_icon = os.path.join(ROOT, "assets", "icon.png")

if not os.path.isfile(app_icon):
    app_icon = None

datas = []
icon_png = os.path.join(ROOT, "assets", "icon.png")
if os.path.isfile(icon_png):
    datas.append((icon_png, "assets"))

sf_license = os.path.join(ROOT, "assets", "stockfish", "LICENSE.txt")
if os.path.isfile(sf_license):
    datas.append((sf_license, "stockfish"))

binaries = []
sf_bin = os.path.join(ROOT, "assets", "stockfish", sf_dir, sf_name)
if os.path.isfile(sf_bin):
    binaries.append((sf_bin, "stockfish"))
else:
    print(f"WARNING: Stockfish binary not found at {sf_bin}; run tools/fetch_stockfish.py to bundle it.")

a = Analysis(
    ["main.py"],
    pathex=[ROOT],
    binaries=binaries,
    datas=datas,
    hiddenimports=[
        "ui",
        "bots",
        "engine",
        "fx",
        "gfx",
        "pieces_data",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter.test"],
    noarchive=False,
)

pyz = PYZ(a.pure)

if is_macos:
    exe = EXE(
        pyz,
        a.scripts,
        [],
        exclude_binaries=True,
        name="GreatChess",
        debug=False,
        bootloader_ignore_signals=False,
        strip=False,
        upx=False,
        console=False,
        disable_windowed_traceback=False,
        target_arch=None,
        icon=app_icon,
    )
    coll = COLLECT(
        exe,
        a.binaries,
        a.datas,
        strip=False,
        upx=False,
        name="GreatChess",
    )
    app = BUNDLE(
        coll,
        name="GreatChess.app",
        icon=app_icon,
        bundle_identifier="com.greatchess.app",
    )
else:
    exe = EXE(
        pyz,
        a.scripts,
        a.binaries,
        a.datas,
        [],
        name="GreatChess",
        debug=False,
        bootloader_ignore_signals=False,
        strip=False,
        upx=False,
        upx_exclude=[],
        runtime_tmpdir=None,
        console=False,
        disable_windowed_traceback=False,
        icon=app_icon if is_win else None,
    )
