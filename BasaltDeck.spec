# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_all

datas = [("assets/basaltdeck.ico", "assets")]
binaries = []
hiddenimports = []

tmp = collect_all("customtkinter")
datas += tmp[0]
binaries += tmp[1]
hiddenimports += tmp[2]

a = Analysis(
    ["basalt_launcher.py"],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["numpy", "PIL", "pytest", "setuptools"],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

# v1.6.0 启动提速：onedir（COLLECT）替代 onefile，免去每次启动解包 _MEI 约 3–5 s
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="BasaltDeck",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=["assets/basaltdeck.ico"],
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="BasaltDeck",
)
