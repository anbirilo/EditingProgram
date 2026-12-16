# -*- mode: python ; coding: utf-8 -*-
"""Спецификация PyInstaller для VerticalCut.

Сборка:  .venv\\Scripts\\pyinstaller.exe verticalcut.spec --noconfirm
Результат: dist\\VerticalCut\\VerticalCut.exe (onedir — быстрый старт).

FFmpeg НЕ пакуется: приложение требует системный ffmpeg (winget install
Gyan.FFmpeg) — core.ffmpeg_check сам его находит. Whisper-модели тоже не
пакуются — скачиваются в пользовательский кеш при первом анализе.
"""

import os
import sys

sys.path.insert(0, SPECPATH)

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

# Переносимая сборка: ffmpeg/ffprobe с машины сборки — внутрь комплекта.
from core.ffmpeg_check import FFMPEG_NAME, FFPROBE_NAME, find_binary  # noqa: E402

for name in (FFMPEG_NAME, FFPROBE_NAME):
    exe = find_binary(name)
    if exe:
        binaries.append((exe, "."))
        print(f"SPEC: bundling {name} <- {exe}")

# Whisper-модель из комплекта (models/<имя> рядом со spec), если скачана.
from config.settings import settings as _cfg  # noqa: E402

_model_dir = os.path.join(SPECPATH, "models", _cfg.whisper_model)
if os.path.isdir(_model_dir):
    for f in os.listdir(_model_dir):
        fp = os.path.join(_model_dir, f)
        if os.path.isfile(fp):
            datas.append((fp, os.path.join("models", _cfg.whisper_model)))
    print(f"SPEC: bundling whisper model '{_cfg.whisper_model}' ({len(os.listdir(_model_dir))} files)")
else:
    print(f"SPEC: no bundled model dir {_model_dir} (будет скачиваться при первом анализе)")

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
