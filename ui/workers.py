"""Фоновые потоки для тяжёлых операций (Этап 5).

QThread + сигналы: GUI не блокируется. Отмена рендера — threading.Event,
который доходит до run_ffmpeg и терминирует процесс ffmpeg.
Работер не трогает виджеты — только эмитит сигналы.
"""

from __future__ import annotations

import logging
import shutil
import threading
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QThread, Signal

from config.settings import Settings
from core import audio, cutter, subtitles
from core.analyzer import AnalysisResult, analyze
from core.compositor import compose_frame
from core.segments import SegmentPlan
from core.timeline import map_words
from utils.run import Cancelled

log = logging.getLogger(__name__)


class AnalyzeWorker(QThread):
    """Анализ исходника: тишина + движение + речь -> сегменты."""

    progress = Signal(float, str)
    finished_ok = Signal(object)   # AnalysisResult
    failed = Signal(str)

    def __init__(self, video: str, cfg: Settings, parent=None):
        super().__init__(parent)
        self._video = video
        self._cfg = cfg

    def run(self) -> None:
        try:
            result = analyze(
                self._video, self._cfg,
                progress=lambda f, l: self.progress.emit(f, l),
            )
            self.finished_ok.emit(result)
        except Exception as e:  # noqa: BLE001 — любая ошибка уходит в GUI
            log.exception("Анализ упал")
            self.failed.emit(str(e))


class ExportWorker(QThread):
    """Полный рендер: вырезка -> кадр -> субтитры -> музыка -> контейнер."""

    progress = Signal(float, str)
    finished_ok = Signal(str)
    failed = Signal(str)
    cancelled = Signal()

    def __init__(
        self,
        main_video: str,
        bottom_video: str,
        music_path: str | None,
        plan: SegmentPlan,
        words: list,
        cfg: Settings,
        out_path: str,
        parent=None,
    ):
        super().__init__(parent)
        self._main = main_video
        self._bottom = bottom_video
        self._music = music_path
        self._plan = plan
        self._words = words
        self._cfg = cfg
        self._out = out_path
        self._cancel = threading.Event()

    def cancel(self) -> None:
        self._cancel.set()

    def _step(self, base: float, weight: float, label: str, frac: float) -> None:
        self.progress.emit(base + weight * max(0.0, min(1.0, frac)), label)

    def run(self) -> None:
        try:
            cfg = self._cfg
            out = Path(self._out)
            tmp = out.parent / "_export_tmp"
            tmp.mkdir(parents=True, exist_ok=True)

            has_subs = bool(self._words)
            # Доли общего прогресса зависят от наличия шагов.
            if has_subs:
                w_cut, w_frame, w_subs, w_mix = 0.28, 0.34, 0.28, 0.09
            else:
                w_cut, w_frame, w_subs, w_mix = 0.38, 0.56, 0.0, 0.05

            # 1. Вырезка и склейка сегментов.
            cut = cutter.cut_segments(
                self._main, self._plan.segments, tmp / "cut.mp4", cfg,
                progress=lambda f: self._step(0.0, w_cut, "Нарезка видео", f),
                cancel_event=self._cancel,
            )

            # 2. Финальный кадр: blur-фон + верх + нижнее.
            frame = compose_frame(
                str(cut), self._bottom, str(tmp / "frame.mp4"), cfg,
                progress=lambda f: self._step(w_cut, w_frame, "Сборка кадра", f),
                cancel_event=self._cancel,
            )

            # 3. Субтитры по словам с пересчитанными таймингами.
            if has_subs:
                mapped = map_words(self._words, self._plan.segments)
                ass = subtitles.build_ass(mapped, tmp / "subs.ass", cfg)
                frame = subtitles.burn_subtitles(
                    frame, ass, tmp / "burned.mp4", cfg,
                    progress=lambda f: self._step(w_cut + w_frame, w_subs, "Субтитры", f),
                    cancel_event=self._cancel,
                )

            # 4. Музыка с ducking (опционально) и сборка контейнера.
            if self._music and Path(self._music).is_file():
                mix = audio.mix_audio(
                    frame, self._music, tmp / "mix.m4a", cfg,
                    progress=lambda f: self._step(w_cut + w_frame + w_subs, w_mix, "Музыка", f),
                    cancel_event=self._cancel,
                )
                audio.mux_audio(frame, mix, out)
            else:
                shutil.copyfile(frame, out)

            self._step(0.99, 0.01, "Готово", 1.0)
            self.finished_ok.emit(str(out))
        except Cancelled:
            self.cancelled.emit()
        except Exception as e:  # noqa: BLE001
            log.exception("Экспорт упал")
            self.failed.emit(str(e))
