# Builds the packaged app into dist/SaltSync:  pyinstaller packaging/saltsync.spec
import os
import sys

import deno
from PyInstaller.utils.hooks import collect_all, collect_submodules, copy_metadata

root = os.path.dirname(SPECPATH)
assets = os.path.join(root, "saltsync", "assets")
windows = sys.platform == "win32"

datas, binaries, hidden = [(assets, "saltsync/assets")], [(os.fspath(deno.find_deno_bin()), ".")], []
for name in ("LICENSE", "THIRD_PARTY.md"):
    datas.append((os.path.join(root, name), "."))
for package in ("yt_dlp", "yt_dlp_ejs", "ytmusicapi", "imageio_ffmpeg"):
    d, b, h = collect_all(package)
    datas, binaries, hidden = datas + d, binaries + b, hidden + h
datas += copy_metadata("yt-dlp")
hidden += collect_submodules("mutagen")
if windows:
    hidden += collect_submodules("windows_toasts") + collect_submodules("winrt")

a = Analysis([os.path.join(SPECPATH, "start.py")], pathex=[root], datas=datas, binaries=binaries,
             hiddenimports=hidden, excludes=["tkinter", "PySide6.QtQml", "PySide6.QtQuick"])
exe = EXE(PYZ(a.pure), a.scripts, exclude_binaries=True, name="SaltSync", console=False,
          icon=os.path.join(assets, "icon.ico") if windows else None)
COLLECT(exe, a.binaries, a.datas, name="SaltSync")
