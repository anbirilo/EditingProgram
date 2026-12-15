"""Поиск и проверка ffmpeg/ffprobe.

Почему не пакеты вроде imageio-ffmpeg: они кладут в site-packages только
ffmpeg, а нам обязателен ffprobe (метаданные). Поэтому требуем системный
FFmpeg и умеем находить его в PATH и типовых местах установки (winget и т.д.).
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path

from config.settings import settings

IS_WINDOWS = os.name == "nt"
FFMPEG_NAME = "ffmpeg.exe" if IS_WINDOWS else "ffmpeg"
FFPROBE_NAME = "ffprobe.exe" if IS_WINDOWS else "ffprobe"

# Типовые места установки на Windows (в т.ч. «псевдонимы» winget).
_EXTRA_DIRS = [
    Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WinGet" / "Links",
    Path("C:/ffmpeg/bin"),
    Path("C:/Program Files/ffmpeg/bin"),
    Path.home() / "ffmpeg" / "bin",
]

_resolved: dict[str, str] = {}


def find_binary(name: str, configured: str | None = None) -> str | None:
    """Найти бинарник: явный путь из конфига -> PATH -> типовые каталоги."""
    if configured and Path(configured).is_file():
        return str(Path(configured))
    found = shutil.which(name)
    if found:
        return found
    for d in _EXTRA_DIRS:
        cand = d / name
        if cand.is_file():
            return str(cand)
    return None


def ensure_ffmpeg() -> dict[str, str]:
    """Гарантирует наличие ffmpeg и ffprobe. Кеширует найденные пути."""
    if _resolved:
        return _resolved

    ffmpeg = find_binary(FFMPEG_NAME, settings.ffmpeg_path)
    ffprobe = find_binary(FFPROBE_NAME, settings.ffprobe_path)

    missing = [n for n, p in (("ffmpeg", ffmpeg), ("ffprobe", ffprobe)) if not p]
    if missing:
        raise FileNotFoundError(
            f"Не найдено: {', '.join(missing)}.\n"
            "Установи FFmpeg одним из способов:\n"
            "  winget install Gyan.FFmpeg\n"
            "  или скачай с https://www.gyan.dev/ffmpeg/builds/\n"
            "и пропиши путь в config/settings.py (Settings.ffmpeg_path)."
        )

    _resolved["ffmpeg"] = ffmpeg
    _resolved["ffprobe"] = ffprobe
    return _resolved


def versions() -> dict[str, str]:
    """Первые строк вывода `ffmpeg -version` / `ffprobe -version`."""
    from utils.run import run_tool

    out: dict[str, str] = {}
    for key in ("ffmpeg", "ffprobe"):
        cp = run_tool([ensure_ffmpeg()[key], "-version"])
        first = (cp.stdout or cp.stderr).splitlines()
        out[key] = first[0] if first else "?"
    return out
