"""Download official Stockfish 19 binary for a target platform.

Usage:
  python tools/fetch_stockfish.py                  # auto-detect host platform
  python tools/fetch_stockfish.py android-arm64    # explicit target
  python tools/fetch_stockfish.py linux-x86_64     # explicit target

Supported targets:
  linux-arm64, linux-x86_64, windows-x86_64, macos-universal, android-arm64
"""
import os
import platform
import shutil
import stat
import sys
import tarfile
import tempfile
import urllib.request
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SF_TAG = "sf_19"
BASE_URL = f"https://github.com/official-stockfish/Stockfish/releases/download/{SF_TAG}"

TARGETS = {
    "linux-arm64": ("stockfish-linux-arm64-universal.tar.gz", "stockfish", False),
    "linux-x86_64": ("stockfish-linux-x86-64-universal.tar.gz", "stockfish", False),
    "windows-x86_64": ("stockfish-windows-x86-64-universal.zip", "stockfish.exe", True),
    "macos-universal": ("stockfish-macos-universal.tar.gz", "stockfish", False),
    "android-arm64": ("stockfish-android-arm64-universal.tar.gz", "libstockfish.so", False),
}


def detect_target():
    mach = (platform.machine() or "").lower()
    if sys.platform == "win32":
        return "windows-x86_64"
    if sys.platform == "darwin":
        return "macos-universal"
    if "aarch64" in mach or "arm64" in mach:
        return "linux-arm64"
    return "linux-x86_64"


def _find_binary(extract_dir, is_win):
    best = None
    best_size = 0
    for dirpath, _, filenames in os.walk(extract_dir):
        for name in filenames:
            low = name.lower()
            if not low.startswith("stockfish"):
                continue
            if is_win and not low.endswith(".exe"):
                continue
            if not is_win and (low.endswith(".cpp") or low.endswith(".h") or low.endswith(".sh")
                               or low.endswith(".md") or low.endswith(".txt") or low.endswith(".awk")
                               or low.endswith(".exe")):
                continue
            full = os.path.join(dirpath, name)
            sz = os.path.getsize(full)
            if sz > best_size:
                best = full
                best_size = sz
    return best


def fetch(target):
    if target not in TARGETS:
        raise SystemExit(f"Unknown target {target!r}. Valid: {', '.join(TARGETS)}")
    archive_name, out_name, is_win = TARGETS[target]
    url = f"{BASE_URL}/{archive_name}"

    if target == "android-arm64":
        out_dir = os.path.join(ROOT, "android_libs", "arm64-v8a")
    else:
        out_dir = os.path.join(ROOT, "assets", "stockfish", target)
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, out_name)

    if os.path.isfile(out_path) and os.path.getsize(out_path) > 10_000_000:
        print(f"Already present: {out_path}")
        return out_path

    print(f"Downloading {url} ...")
    with tempfile.TemporaryDirectory() as tmp:
        arc_path = os.path.join(tmp, archive_name)
        urllib.request.urlretrieve(url, arc_path)
        ext_dir = os.path.join(tmp, "extracted")
        os.makedirs(ext_dir, exist_ok=True)

        if archive_name.endswith(".zip"):
            with zipfile.ZipFile(arc_path, "r") as zf:
                zf.extractall(ext_dir)
        else:
            with tarfile.open(arc_path, "r:gz") as tf:
                tf.extractall(ext_dir)

        src_bin = _find_binary(ext_dir, is_win)
        if not src_bin:
            raise SystemExit(f"Could not find Stockfish binary inside {archive_name}")
        shutil.copy2(src_bin, out_path)
        if not is_win:
            st = os.stat(out_path)
            os.chmod(out_path, st.st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

        # Copy GPL-3.0 license file alongside bundled binaries
        lic_dir = os.path.join(ROOT, "assets", "stockfish")
        os.makedirs(lic_dir, exist_ok=True)
        for dirpath, _, filenames in os.walk(ext_dir):
            if "Copying.txt" in filenames:
                shutil.copy2(os.path.join(dirpath, "Copying.txt"), os.path.join(lic_dir, "LICENSE.txt"))
                break

    print(f"Installed: {out_path} ({os.path.getsize(out_path) // (1024 * 1024)} MB)")
    return out_path


if __name__ == "__main__":
    tgt = sys.argv[1] if len(sys.argv) > 1 else detect_target()
    fetch(tgt)
