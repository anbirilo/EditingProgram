# -*- mode: python ; coding: utf-8 -*-
"""Спецификация PyInstaller для VerticalCut.

Сборка:  .venv\\Scripts\\pyinstaller.exe verticalcut.spec --noconfirm
Результат: dist\\VerticalCut\\VerticalCut.exe (onedir — быстрый старт).

FFmpeg НЕ пакуется: приложение требует системный ffmpeg (winget install
Gyan.FFmpeg) — core.ffmpeg_check сам его находит. Whisper-модели тоже не
пакуются — скачиваются в пользовательский кеш при первом анализе.
"""

from PyInstaller.utils.hooks import collect_all

datas = []
binaries = []
hiddenimports = []

# Бинарные пакеты с нативными DLL/ассетами — собираем целиком.
for pkg in ("ctranslate2", "faster_whisper", "onnxruntime", "tokenizers", "av", "cv2"):
    d, b, h = collect_all(pkg)
    datas += d
    binaries += b
    hiddenimports += h

a = Analysis(
    ["main.py"],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    excludes=[
        # Неиспользуемые тяжёлые модули Qt и чужие GUI-фреймворки.
        "PySide6.QtWebEngineCore",
        "PySide6.QtWebEngineWidgets",
        "PySide6.QtWebChannel",
        "PySide6.QtQml",
        "PySide6.QtQuick",
        "PySide6.QtQuick3D",
        "PySide6.QtCharts",
        "tkinter",
        "PyQt5",
        "PyQt6",
        "torch",
        "matplotlib",
    ],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="VerticalCut",
    debug=False,
    console=False,   # GUI-приложение: без чёрного окна консоли
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    name="VerticalCut",
)
