"""Выбор видеокодировщика: NVENC/QSV, если доступны, иначе libx264 (Этап 6).

Аппаратные кодеки не всегда работают «из коробки» (нужны драйверы и GPU),
поэтому доступность проверяется честным пробным кодированием одного кадра,
а не по списку `-encoders`. Результат кешируется на время работы процесса.

CRF у libx264 — это качество; у NVENC/QSV эквивалент — `-cq` / `-global_quality`,
поэтому одно значение cfg.crf обслуживается всеми кодировщиками.
"""

from __future__ import annotations

import logging

from config.settings import Settings

log = logging.getLogger(__name__)

_avail: dict[str, bool] = {}


def probe_encoder(name: str) -> bool:
    """Может ли текущий ffmpeg закодировать кадр этим кодировщиком?"""
    if name in _avail:
        return _avail[name]
    from core.ffmpeg_check import ensure_ffmpeg
    from utils.run import run_tool

    cp = run_tool([
        ensure_ffmpeg()["ffmpeg"],
        "-hide_banner", "-loglevel", "error",
        "-f", "lavfi", "-i", "color=c=black:s=256x256:r=1",
        "-frames:v", "1",
        "-c:v", name,
        "-f", "null", "-",
    ], timeout=30)
    _avail[name] = cp.returncode == 0
    log.info("Кодировщик %s: %s", name, "доступен" if _avail[name] else "нет")
    return _avail[name]


def detect_encoders() -> dict[str, bool]:
    """Проверить все аппаратные кодировщики (для GUI/диагностики)."""
    probe_encoder("h264_nvenc")
    probe_encoder("h264_qsv")
    return dict(_avail)


def pick_encoder(cfg: Settings) -> str:
    """Разрешить cfg.encoder ('auto'|'libx264'|'h264_nvenc'|'h264_qsv') в конкретный."""
    choice = (cfg.encoder or "auto").lower()
    if choice == "auto":
        for candidate in ("h264_nvenc", "h264_qsv"):
            if probe_encoder(candidate):
                return candidate
        return "libx264"
    if choice != "libx264" and not probe_encoder(choice):
        log.warning("Кодировщик %s недоступен — откат на libx264", choice)
        return "libx264"
    return choice


def video_args(cfg: Settings) -> list[str]:
    """Аргументы ffmpeg для кодирования видео выбранным кодировщиком."""
    enc = pick_encoder(cfg)
    if enc == "h264_nvenc":
        return ["-c:v", "h264_nvenc", "-preset", "p5", "-tune", "hq",
                "-rc", "vbr", "-cq", str(cfg.crf), "-b:v", "0",
                "-pix_fmt", "yuv420p"]
    if enc == "h264_qsv":
        return ["-c:v", "h264_qsv", "-preset", "faster",
                "-global_quality", str(cfg.crf), "-pix_fmt", "yuv420p"]
    return ["-c:v", "libx264", "-preset", cfg.preset, "-crf", str(cfg.crf),
            "-pix_fmt", "yuv420p"]
