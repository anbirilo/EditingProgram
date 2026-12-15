"""Оркестратор анализа видео: тишина + движение + речь -> сегменты (Этап 2)."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from config.settings import Settings, settings
from core import asr, motion, silence
from core.probe import VideoInfo, probe
from core.segments import Segment, SegmentPlan

log = logging.getLogger(__name__)

# Колбэк прогресса: progress_cb(доля 0..1, "человеческое" название шага)
ProgressCB = Callable[[float, str], None]


@dataclass
class AnalysisResult:
    info: VideoInfo
    words: list = field(default_factory=list)               # core.asr.Word
    silences: list[tuple[float, float]] = field(default_factory=list)
    motion: list[tuple[float, float]] = field(default_factory=list)
    segments: list[Segment] = field(default_factory=list)

    def to_plan(self) -> SegmentPlan:
        return SegmentPlan(video=self.info.path, segments=self.segments)


def analyze(
    video_path: str | Path,
    cfg: Settings = settings,
    progress: ProgressCB | None = None,
) -> AnalysisResult:
    """Полный анализ исходника. Тяжёлые шаги идут по порядку, GUI-поток
    на этапе 5 будет вызывать это в QThread и красить прогресс по callback."""
    def report(frac: float, label: str) -> None:
        if progress:
            progress(frac, label)

    info = probe(video_path)
    report(0.05, "Метаданные")

    report(0.10, "Детекция тишины")
    silences = silence.detect_silences(video_path, cfg, duration=info.duration)

    report(0.20, "Анализ движения")
    motion_iv = motion.analyze_motion(video_path, cfg, duration=info.duration)

    report(0.40, "Распознавание речи")
    words = asr.transcribe(video_path, cfg)

    report(0.90, "Выбор сегментов")
    segments = segments_select(words, motion_iv, info.duration, cfg)

    report(1.0, "Готово")
    return AnalysisResult(info=info, words=words, silences=silences,
                          motion=motion_iv, segments=segments)


def segments_select(words, motion_iv, duration: float, cfg: Settings) -> list[Segment]:
    """Тонкая обёртка над чистой функцией — удобно подменять в тестах."""
    from core.segments import select_segments

    return select_segments(words, motion_iv, duration, cfg)
