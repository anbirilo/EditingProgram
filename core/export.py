"""Полный рендер одного видео: общий пайплайн для GUI и батча (Этап 6).

Порядок шагов (у каждого — доля общего прогресса):
  [анализ, если сегменты не переданы] -> вырезка -> кадр из двух половин ->
  субтитры -> музыка с ducking -> сборка контейнера.

Отмена в любой момент (cancel_event) прерывает текущий ffmpeg и пробрасывает
utils.run.Cancelled.
"""

from __future__ import annotations

import logging
import shutil
from pathlib import Path
from typing import Callable

from config.settings import Settings
from core import audio, cutter, subtitles
from core.analyzer import analyze
from core.compositor import compose_frame
from core.segments import SegmentPlan
from core.timeline import map_words
from utils.run import Cancelled
log = logging.getLogger(__name__)

# progress(доля 0..1, человеческая подпись шага)
ProgressCB = Callable[[float, str], None]


def export_video(
    main_video: str,
    bottom_video: str,
    music_path: str | None,
    cfg: Settings,
    out_path: str | Path,
    plan: SegmentPlan | None = None,
    words: list | None = None,
    progress: ProgressCB | None = None,
    cancel_event=None,
    bottom_start: float | None = None,
    bottom_loop: bool = False,
    music_start: float | None = None,
    music_loop: bool = True,
) -> Path:
    """Собрать вертикальный ролик из одного исходника.

    plan/words — готовый результат анализа (из GUI). Если не переданы,
    анализ выполняется на месте (так работает пакетная обработка).
    bottom_start/bottom_loop и music_start/music_loop — куски нижнего видео
    и музыки для серии клипов (по умолчанию — старое поведение целиком).
    """
    report = progress or (lambda f, l: None)
    out = Path(out_path)
    tmp = out.parent / "_export_tmp"
    tmp.mkdir(parents=True, exist_ok=True)

    has_subs = bool(words)
    if plan is None or not plan.segments:
        result = analyze(main_video, cfg, progress=lambda f, l: report(f * 0.15, f"Анализ: {l}"))
        plan = result.to_plan()
        words = result.words
        base_shift = 0.15
        weights = (0.24, 0.30, 0.25, 0.06)
    else:
        base_shift = 0.0
        weights = (0.28, 0.34, 0.28, 0.10) if has_subs else (0.38, 0.56, 0.0, 0.06)

    # 1. Вырезка и склейка сегментов.
    cut = cutter.cut_segments(
        main_video, plan.segments, tmp / "cut.mp4", cfg,
        progress=lambda f: report(base_shift + weights[0] * f, "Нарезка видео"),
        cancel_event=cancel_event,
    )

    # 2. Финальный кадр: верхнее + нижнее видео.
    frame = compose_frame(
        str(cut), bottom_video, str(tmp / "frame.mp4"), cfg,
        progress=lambda f: report(base_shift + weights[0] + weights[1] * f, "Сборка кадра"),
        cancel_event=cancel_event,
        bottom_start=bottom_start,
        bottom_loop=bottom_loop,
    )

    # 3. Субтитры по словам с пересчитанными таймингами.
    if has_subs:
        mapped = map_words(words, plan.segments)
        ass = subtitles.build_ass(mapped, tmp / "subs.ass", cfg)
        frame = subtitles.burn_subtitles(
            frame, ass, tmp / "burned.mp4", cfg,
            progress=lambda f: report(base_shift + weights[0] + weights[1] + weights[2] * f, "Субтитры"),
            cancel_event=cancel_event,
        )

    # 4. Музыка с ducking (опционально) и сборка контейнера.
    if music_path and Path(music_path).is_file():
        mix = audio.mix_audio(
            frame, music_path, tmp / "mix.m4a", cfg,
            progress=lambda f: report(base_shift + weights[0] + weights[1] + weights[2] + weights[3] * f, "Музыка"),
            cancel_event=cancel_event,
            music_start=music_start,
            music_loop=music_loop,
        )
        audio.mux_audio(frame, mix, out)
    else:
        log.info("Музыка не задана — собираю кадр с исходным звуком")
        shutil.copyfile(frame, out)

    log.info("Экспорт готов: %s", out)
    return out
