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
from utils.run import parse_out_time, run_ffmpeg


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


def compose_frame(
    main_video: str,
    bottom_video: str,
    out_path: str,
    cfg: Settings = settings,
    duration: float | None = None,
    progress=None,
    cancel_event=None,
) -> Path:
    """Финальный кадр 1080x1920 (Этап 4):

      +-----------------------+
      |  основное видео       | <- вписано в верхнюю половину,
      |  (вписано, 1080x960)  |    фон под ним — размытая копия основного
      +-----------------------+
      |  нижнее видео         | <- кроп «по заполнению», зациклено,
      |  (кроп, 1080x960)     |    без звука
      +-----------------------+

    Размытый фон: копия основного видео уменьшается в blur_downscale раз,
    блюрится (gblur, sigma=blur_sigma) и растягивается на весь кадр.
    Так фон в разы быстрее, чем блюр полного разрешения, а визуально
    одинаково «залипательный».

    Звук основного проходит насквозь (-map 0:a?); музыка миксуется
    отдельно (core/audio.py) и подменяется на этапе сборки без перекодирования.
    """
    from core.ffmpeg_check import ensure_ffmpeg
    from core.probe import probe as probe_file

    main_info = probe_file(main_video)
    if duration is None:
        duration = main_info.duration

    w, fps = cfg.out_width, cfg.out_fps
    half = cfg.half_height()
    # Маленький размер для быстрого блюра (чётные значения).
    sw = max(2, w // cfg.blur_downscale // 2 * 2)
    sh = max(2, cfg.out_height // cfg.blur_downscale // 2 * 2)

    graph = (
        # Основное — в две копии: на фон и наверх.
        f"[0:v]fps={fps},split=2[m1][m2];"
        # Фон: уменьшить с запасом -> блюр -> растянуть на весь кадр.
        f"[m1]scale={sw}:{sh}:force_original_aspect_ratio=increase,"
        f"crop={sw}:{sh},gblur=sigma={cfg.blur_sigma},scale={w}:{cfg.out_height}[bg];"
        # Основное: вписать в верхнюю половину.
        f"[m2]scale={w}:{half}:force_original_aspect_ratio=decrease:force_divisible_by=2,"
        f"setsar=1[main];"
        # Наложить основное по центру верхней половины поверх фона.
        f"[bg][main]overlay=(W-w)/2:({half}-h)/2[top];"
        # Нижнее: кроп «по заполнению», положить ровно в нижнюю половину.
        f"[1:v]fps={fps},"
        f"scale={w}:{half}:force_original_aspect_ratio=increase:force_divisible_by=2,"
        f"setsar=1,crop={w}:{half}[bot];"
        f"[top][bot]overlay=0:{half}[v]"
    )

    ffmpeg = ensure_ffmpeg()["ffmpeg"]
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    args = [
        ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
        "-progress", "pipe:1", "-nostats",
        "-i", str(main_video),
        "-stream_loop", "-1", "-i", str(bottom_video),
        "-filter_complex", graph,
        "-map", "[v]",
        "-map", "0:a?",               # звук только у основного; нижнее — беззвучное
        "-c:v", "libx264",
        "-preset", cfg.preset,
        "-crf", str(cfg.crf),
        "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", cfg.audio_bitrate,
        "-shortest",
        "-t", f"{duration:.3f}",
        "-movflags", "+faststart",
        str(out),
    ]

    def on_line(line: str) -> None:
        if progress:
            t = parse_out_time(line)
            if t is not None:
                progress(min(1.0, t / duration) if duration else 1.0)

    code, tail = run_ffmpeg(args, on_line=on_line, cancel_event=cancel_event)
    if code != 0:
        raise RuntimeError("ffmpeg (compose_frame) упал:\n" + "\n".join(tail[-30:]))
    return out
