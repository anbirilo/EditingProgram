"""Фоновые потоки для тяжёлых операций (Этапы 5-6).

QThread + сигналы: GUI не блокируется. Отмена — threading.Event, который
доходит до run_ffmpeg и терминирует процесс ffmpeg. Работер не трогает
виджеты — только эмитит сигналы.

Пайплайн рендера живёт в core/export.py — тот же код использует и
пакетная обработка (ui/batch_dialog.py).
"""

from __future__ import annotations

import logging
import threading
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QThread, Signal

from config.settings import Settings
from core.analyzer import analyze
from core.batch import process_many
from core.export import export_video
from core.series import build_series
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
    """Полный рендер одного видео (обёртка над core.export)."""

    progress = Signal(float, str)
    finished_ok = Signal(str)
    failed = Signal(str)
    cancelled = Signal()

    def __init__(
        self,
        main_video: str,
        bottom_video: str,
        music_path: str | None,
        plan,
        words: list,
        cfg: Settings,
        out_path: str,
        parent=None,
    ):
        super().__init__(parent)
        self._args = dict(
            main_video=main_video,
            bottom_video=bottom_video,
            music_path=music_path,
            cfg=cfg,
            out_path=out_path,
            plan=plan,
            words=words,
        )
        self._cancel_event = threading.Event()

    def cancel(self) -> None:
        self._cancel_event.set()

    def run(self) -> None:
        try:
            out = export_video(
                progress=lambda f, l: self.progress.emit(f, l),
                cancel_event=self._cancel_event,
                **self._args,
            )
            self.finished_ok.emit(str(out))
        except Cancelled:
            self.cancelled.emit()
        except Exception as e:  # noqa: BLE001
            log.exception("Экспорт упал")
            self.failed.emit(str(e))


class BatchWorker(QThread):
    """Пакетная обработка: export_video по каждому файлу."""

    progress = Signal(float, str)
    finished_ok = Signal(object)   # list[BatchItem]
    failed = Signal(str)
    cancelled = Signal()

    def __init__(self, files: list[str], bottom_video: str, music_path: str | None,
                 cfg: Settings, out_dir: str, parent=None):
        super().__init__(parent)
        self._files = files
        self._bottom = bottom_video
        self._music = music_path
        self._cfg = cfg
        self._out_dir = out_dir
        self._cancel_event = threading.Event()

    def cancel(self) -> None:
        self._cancel_event.set()

    def run(self) -> None:
        try:
            items = process_many(
                self._files, self._bottom, self._music, replace(self._cfg),
                self._out_dir,
                progress=lambda f, l: self.progress.emit(f, l),
                cancel_event=self._cancel_event,
            )
            self.finished_ok.emit(items)
        except Cancelled:
            self.cancelled.emit()
        except Exception as e:  # noqa: BLE001
            log.exception("Батч упал")
            self.failed.emit(str(e))


class SeriesWorker(QThread):
    """Серия клипов из одного длинного исходника (анализ один раз)."""

    progress = Signal(float, str)
    finished_ok = Signal(object)   # list[Path]
    failed = Signal(str)
    cancelled = Signal()

    def __init__(self, source: str, bottom_files: list[str], music_path: str | None,
                 cfg: Settings, out_dir: str, parent=None):
        super().__init__(parent)
        self._source = source
        self._bottom_files = bottom_files
        self._music = music_path
        self._cfg = cfg
        self._out_dir = out_dir
        self._cancel_event = threading.Event()

    def cancel(self) -> None:
        self._cancel_event.set()

    def run(self) -> None:
        try:
            paths = build_series(
                self._source, self._bottom_files, self._music, replace(self._cfg),
                self._out_dir,
                progress=lambda f, l: self.progress.emit(f, l),
                cancel_event=self._cancel_event,
            )
            self.finished_ok.emit(paths)
        except Cancelled:
            self.cancelled.emit()
        except Exception as e:  # noqa: BLE001
            log.exception("Серия упала")
            self.failed.emit(str(e))
