# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path

# Este spec gera somente o launcher Abrir_TuboVision.exe.
# O launcher atualizado NÃO empacota ai_module dentro dele.
# Ele localiza a raiz do projeto e executa ai_module/run_app.py pela .venv atual,
# evitando abrir um TuboVision.exe antigo/desatualizado em ai_module/dist.
SPEC_DIR = Path.cwd()

a = Analysis(
    ['Abrir_TuboVision.py'],
    pathex=[str(SPEC_DIR)],
    binaries=[],
    datas=[],
    hiddenimports=[
        'tkinter',
        'tkinter.ttk',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        'pytest',
        'unittest',
    ],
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
    name='Abrir_TuboVision',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
