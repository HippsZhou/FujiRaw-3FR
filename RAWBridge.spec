# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_dynamic_libs

binaries = []
binaries += collect_dynamic_libs('rawpy')


a = Analysis(
    ['run.py'],
    pathex=[],
    binaries=binaries,
    datas=[("assets/" + name, "assets") for name in (
        "paired_sony.csv", "x2dii.bin", "gfx100.json",
        "FUJI-Uniform.ico", "layout.bin", "x1d.bin"
    )],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['matplotlib', 'scipy', 'cv2', 'pandas', 'IPython','imagecodecs','zarr'],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='RAW Bridge by HippsZ',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    icon='assets/FUJI-Uniform.ico',
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
