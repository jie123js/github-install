# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_all, collect_submodules

wv_datas, wv_binaries, wv_hiddenimports = collect_all("webview")
backend_submodules = collect_submodules("backend")

datas = [
    ("static", "static"),
    ("data/recipes.json", "data"),
    ("assets/gitstore.ico", "assets"),
] + wv_datas

hiddenimports = list(set(wv_hiddenimports + backend_submodules + ["clr", "pythonnet", "clr_loader"]))

a = Analysis(
    ["desktop.py"],
    pathex=[],
    binaries=wv_binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "matplotlib", "numpy", "pandas", "scipy", "pytest"],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="GitStore",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    icon="assets/gitstore.ico",
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="GitStore",
)
