"""Сборка вертикального кадра 1080x1920 из двух видео.

build_vertical — простейшая сборка времён Этапа 1 (пад + кроп),
осталась для консольных тестов. Рабочая раскладка приложения —
compose_frame ниже (кроп обеих половин + опциональный разделитель).
"""

from __future__ import annotations

from pathlib import Path

from config.settings import Settings, settings
from core.encoder import video_args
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
    bottom_start: float | None = None,
    bottom_loop: bool = False,
) -> Path:
    """Финальный кадр 1080x1920:

      +-----------------------+
      |  основное видео       | <- crop «по заполнению» (без чёрных полос),
      |      1080 x top_h     |    верхняя часть кадра (top_ratio)
      +-----------------------+
      |  нижнее видео         | <- crop «по заполнению», зациклено,
      |      1080 x bottom_h  |    без звука, стык ровно в top_h (без зазора)
      +-----------------------+

    Опциональный разделитель (cfg.divider_*) рисуется drawbox'ом ПОВЕРХ
    стыка — видео не сдвигаются, общая высота остаётся 1920.

    Нижнее видео: по умолчанию (bottom_start=None) зацикливается с начала
    — старое поведение одиночного экспорта. Для серии клипов пул выдаёт
    кусок: bottom_start=тайм-код (без зацикливания), bottom_loop=True —
    аварийное зацикливание с этого места, если кусков не хватило.

    Звук основного проходит насквозь (-map 0:a?); музыка миксуется
    отдельно (core/audio.py) и подменяется на этапе сборки без перекодирования.
    """
    from core.ffmpeg_check import ensure_ffmpeg
    from core.probe import probe as probe_file

    main_info = probe_file(main_video)
    if duration is None:
        duration = main_info.duration

    w, fps = cfg.out_width, cfg.out_fps
    th = cfg.top_split_height()
    bh = cfg.bottom_split_height()

    # Обе половины: масштаб с запасом (cover) + центрированный кроп —
    # кадр заполнен целиком, без полос. vstack складывает их без зазора
    # (ширины равны, высоты могут отличаться при top_ratio != 0.5).
    graph = (
        f"[0:v]fps={fps},"
        f"scale={w}:{th}:force_original_aspect_ratio=increase:force_divisible_by=2,"
        f"setsar=1,crop={w}:{th}[top];"
        f"[1:v]fps={fps},"
        f"scale={w}:{bh}:force_original_aspect_ratio=increase:force_divisible_by=2,"
        f"setsar=1,crop={w}:{bh}[bot];"
        f"[top][bot]vstack=inputs=2"
    )

    # Разделитель поверх стыка: центр линии на границе половин.
    line_h = max(0, int(cfg.divider_height)) if cfg.divider_enabled else 0
    if line_h > 0:
        line_y = max(0, th - line_h // 2)
        color = cfg.divider_color.lstrip("#")
        graph += (
            f",drawbox=x=0:y={line_y}:w={w}:h={line_h}"
            f":color=0x{color}:t=fill[v]"
        )
    else:
        graph += "[v]"

    ffmpeg = ensure_ffmpeg()["ffmpeg"]
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    # Входные опции нижнего видео: по умолчанию — бесконечный цикл с начала;
    # для куска из пула — точный старт без цикла (или цикл в аварийном режиме).
    bottom_input: list[str] = []
    if bottom_start is None or bottom_loop:
        bottom_input += ["-stream_loop", "-1"]
    if bottom_start is not None:
        bottom_input += ["-ss", f"{bottom_start:.3f}"]

    args = [
        ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
        "-progress", "pipe:1", "-nostats",
        "-i", str(main_video),
        *bottom_input, "-i", str(bottom_video),
        "-filter_complex", graph,
        "-map", "[v]",
        "-map", "0:a?",               # звук только у основного; нижнее — беззвучное
        *video_args(cfg),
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
