"""Сборка вертикального кадра 1080x1920 из двух видео (Этап 1).

Схема кадра:
  +-----------------------+
  |    основное видео     | 1080x960 — вписано, поля добиты чёрным (pad)
  +-----------------------+
  |   фоновое видео       | 1080x960 — кроп «по заполнению» (лишнее обрежется)
  +-----------------------+

Размытый фон-подложка под основным видео и субтитры добавляются
на этапах 3-4 — тогда верхняя половина станет полупрозрачным слоем
над blur-фоном, а не падом с чёрным.
"""

from __future__ import annotations

from pathlib import Path

from config.settings import Settings, settings
from core.probe import probe
from utils.run import run_ffmpeg


def build_filter_graph(cfg: Settings) -> str:
    """Граф фильтров: верх/низ по 1080x960 -> vstack в 1080x1920."""
    w, fps = cfg.out_width, cfg.out_fps
    half = cfg.half_height()

    # Основное видео: вписываем в половину кадра, поля добиваем чёрным.
    # force_divisible_by=2 гарантирует чётные размеры (иначе pad может сломаться).
    top = (
        f"[0:v]fps={fps},"
        f"scale={w}:{half}:force_original_aspect_ratio=decrease:force_divisible_by=2,"
        f"setsar=1,pad={w}:{half}:(ow-iw)/2:(oh-ih)/2:black,format=yuv420p[top]"
    )
    # Нижнее: масштаб с запасом (cover) и центрированный кроп — без полос.
    bottom = (
        f"[1:v]fps={fps},"
        f"scale={w}:{half}:force_original_aspect_ratio=increase:force_divisible_by=2,"
        f"setsar=1,crop={w}:{half},format=yuv420p[bot]"
    )
    return f"{top};{bottom};[top][bot]vstack=inputs=2[v]"


def build_vertical(
    main_video: str,
    bottom_video: str,
    out_path: str,
    cfg: Settings = settings,
    duration: float | None = None,
) -> Path:
    """Склеить основное и фоновое видео в вертикальный кадр 1080x1920.

    - Нижнее видео зацикливается (-stream_loop -1) и обрезается по длине основного;
      его звук не используется.
    - duration — обрезать результат до N секунд (по умолчанию — вся длина основного).
    """
    from core.ffmpeg_check import ensure_ffmpeg

    main_info = probe(main_video)
    if duration is None:
        duration = main_info.duration

    ffmpeg = ensure_ffmpeg()["ffmpeg"]
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    args = [
        ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
        "-i", str(main_video),
        "-stream_loop", "-1", "-i", str(bottom_video),  # нижнее — бесконечный цикл
        "-filter_complex", build_filter_graph(cfg),
        "-map", "[v]",
        "-map", "0:a?",              # звук берём только у основного (если есть)
        "-c:v", "libx264",
        "-preset", cfg.preset,
        "-crf", str(cfg.crf),
        "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", cfg.audio_bitrate,
        "-shortest",                 # стоп по концу основного видео
        "-t", f"{duration:.3f}",
        "-movflags", "+faststart",
        str(out),
    ]
    code, tail = run_ffmpeg(args)
    if code != 0:
        raise RuntimeError("ffmpeg завершился с ошибкой:\n" + "\n".join(tail[-30:]))
    return out
