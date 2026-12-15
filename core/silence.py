"""Детекция пауз через ffmpeg silencedetect.

Выгодно именно тут: ffmpeg отдаёт готовые границы тишины без
самописного анализа амплитуд, и работает быстро (только аудио, без видео).
"""

from __future__ import annotations

import logging
import re
from pathlib import Path

from config.settings import Settings, settings

log = logging.getLogger(__name__)

_RE_START = re.compile(r"silence_start:\s*([0-9.]+)")
_RE_END = re.compile(r"silence_end:\s*([0-9.]+)")


def detect_silences(
    video_path: str | Path,
    cfg: Settings = settings,
    duration: float | None = None,
) -> list[tuple[float, float]]:
    """Вернуть участки тишины длиннее silence_min_duration: [(start, end)]."""
    from core.ffmpeg_check import ensure_ffmpeg
    from utils.run import run_tool

    args = [
        ensure_ffmpeg()["ffmpeg"],
        "-hide_banner", "-nostats",
        "-vn",  # видео не декодируем — тишина ищется только в звуке
        "-i", str(video_path),
        "-af",
        f"silencedetect=noise={cfg.silence_threshold_db}dB:d={cfg.silence_min_duration}",
        "-f", "null", "-",
    ]
    cp = run_tool(args)
    if cp.returncode != 0:
        raise RuntimeError(f"silencedetect упал:\n{cp.stderr.strip()[-800:]}")

    silences: list[tuple[float, float]] = []
    pending_start: float | None = None
    for line in (cp.stderr or "").splitlines():
        m = _RE_START.search(line)
        if m:
            pending_start = float(m.group(1))
            continue
        m = _RE_END.search(line)
        if m and pending_start is not None:
            silences.append((pending_start, float(m.group(1))))
            pending_start = None

    # Файл кончился внутри тишины — закрываем интервал до конца.
    if pending_start is not None and duration:
        silences.append((pending_start, duration))

    log.info("Найдено пауз: %d", len(silences))
    return silences
