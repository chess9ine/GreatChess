[app]
title = GreatChess
package.name = greatchess
package.domain = com.greatchess
source.dir = .
source.include_exts = py,png,txt
source.exclude_dirs = .venv,.git,.github,.idea,__pycache__,build,dist,tools,assets/stockfish
version = 1.0.0

requirements = python3,pygame,pyjnius
orientation = landscape
fullscreen = 1

icon.filename = %(source.dir)s/assets/icon.png
presplash.filename = %(source.dir)s/assets/presplash.png
presplash.color = #101326

# Android settings
android.permissions =
android.api = 34
android.minapi = 24
android.archs = arm64-v8a
android.allow_backup = True
android.accept_sdk_license = True

# Package Stockfish 19 inside nativeLibraryDir as libstockfish.so so Android 10+ allows executing it.
# Run: python tools/fetch_stockfish.py android-arm64
android.add_libs_arm64_v8a = android_libs/arm64-v8a/libstockfish.so

p4a.bootstrap = sdl2
p4a.branch = master

[buildozer]
log_level = 2
warn_on_root = 0
