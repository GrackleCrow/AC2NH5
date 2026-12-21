# PyInstaller: the ready-to-run download. pyinstaller ac2nh5.spec -> dist/AC2NH5/ (AC2NH5 = window, ac2nh5-cli = command line and worker)
from PyInstaller.utils.hooks import collect_all, copy_metadata

datas, binaries, hidden = [("README.md", "."), ("LICENSE", "."), ("example-config.json", ".")], [], ["ac_build", "ac_extract", "ac_package"]
for pkg in ("UnityPy", "etcpak", "texture2ddecoder", "archspec", "astc_encoder", "tpk_ar"):
    d, b, h = collect_all(pkg)
    datas += d; binaries += b; hidden += h
for pkg in ("UnityPy", "etcpak", "texture2ddecoder", "archspec", "astc-encoder-py", "tpk-ar", "numpy", "pillow", "attrs", "brotli", "fsspec",
            "lz4", "PySide6-Essentials", "shiboken6"):
    datas += copy_metadata(pkg)                      # with their licence texts
# FMOD (audio, not free software) comes with UnityPy but is not needed here: never put it in the download
no = ["fmod_toolkit", "pyfmodex", "tkinter", "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtNetwork"]
opt = [("X utf8", None, "OPTION"), ("u", None, "OPTION")]


def analyse(script):
    return Analysis([script], pathex=["."], binaries=binaries, datas=datas, hiddenimports=hidden, excludes=no)


gui, cli = analyse("ac2nh5_gui.py"), analyse("ac2nh5.py")
# Linux: the keyboard libraries must all come from the user's system. An older bundled libxkbcommon next to the system's
# libxkbcommon-x11 ends the window at start
for a in (gui, cli):
    a.binaries = [b for b in a.binaries if "libxkbcommon" not in b[0]]
exe_gui = EXE(PYZ(gui.pure), gui.scripts, opt, exclude_binaries=True, name="AC2NH5", console=False)
exe_cli = EXE(PYZ(cli.pure), cli.scripts, opt, exclude_binaries=True, name="ac2nh5-cli", console=True)
COLLECT(exe_gui, gui.binaries, gui.datas, exe_cli, cli.binaries, cli.datas, name="AC2NH5")
