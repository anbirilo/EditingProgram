"""Превью основного видео: кадр по слайдеру (лёгкий скраб без QMediaPlayer).

Кадры декодирует OpenCV по метке времени — этого достаточно, чтобы
проверить, что попало в сегменты; готовый ролик смотрится в плеере.
"""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import QLabel, QSlider, QVBoxLayout, QWidget

from core.probe import media_duration


def _fmt(t: float) -> str:
    m, s = divmod(int(t), 60)
    return f"{m:02d}:{s:02d}"


class PreviewWidget(QWidget):
    """Показывает кадр основного видео в произвольной позиции."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._cap: cv2.VideoCapture | None = None
        self._duration: float = 0.0
        self._frame: np.ndarray | None = None

        self._label = QLabel("Выберите основное видео")
        self._label.setAlignment(Qt.AlignCenter)
        self._label.setMinimumSize(320, 400)
        self._label.setStyleSheet("background:#111; color:#888; border-radius:4px;")

        self._slider = QSlider(Qt.Horizontal)
        self._slider.setRange(0, 0)
        self._slider.valueChanged.connect(self._on_slider)

        self._time = QLabel("00:00 / 00:00")
        self._time.setAlignment(Qt.AlignCenter)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self._label, stretch=1)
        lay.addWidget(self._slider)
        lay.addWidget(self._time)

    # ---------------- публичное ----------------

    def set_video(self, path: str | None) -> None:
        if self._cap is not None:
            self._cap.release()
            self._cap = None
        if path and Path(path).is_file():
            self._cap = cv2.VideoCapture(path)
            self._duration = media_duration(path)
            self._slider.blockSignals(True)
            self._slider.setRange(0, max(1, int(self._duration * 1000)))
            self._slider.blockSignals(False)
            self._show(0.0)
        else:
            self._duration = 0.0
            self._label.setText("Выберите основное видео")
            self._slider.setRange(0, 0)
            self._time.setText("00:00 / 00:00")

    def jump_to(self, t: float) -> None:
        """Прыгнуть на время (например, по двойному клику в таймлайне)."""
        if self._duration > 0:
            self._slider.setValue(int(min(t, self._duration) * 1000))

    # ---------------- внутреннее ----------------

    def _on_slider(self, value: int) -> None:
        self._show(value / 1000.0)

    def _show(self, t: float) -> None:
        if self._cap is None:
            return
        self._cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000)
        ok, frame = self._cap.read()
        self._time.setText(f"{_fmt(t)} / {_fmt(self._duration)}")
        if not ok:
            return
        self._frame = frame
        h, w, _ = frame.shape
        img = QImage(frame.data, w, h, 3 * w, QImage.Format_BGR888)
        pix = QPixmap.fromImage(img)
        self._label.setPixmap(pix.scaled(
            self._label.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))
