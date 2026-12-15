"""Таймлайн сегментов: отображение, включение/выключение, перетаскивание границ.

Взаимодействие:
- клик по сегменту — включить/выключить;
- тянуть за левый/правый край — двигать границу (соседние сегменты
  не перекрываются, минимальная длина охраняется);
- двойной клик — прыжок превью на начало сегмента.
"""

from __future__ import annotations

from PySide6.QtCore import QRect, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QWidget

from core.segments import SegmentPlan

_TICK_STEPS = (0.5, 1.0, 2.0, 5.0, 10.0, 15.0, 30.0, 60.0, 120.0, 300.0, 600.0)


class TimelineWidget(QWidget):
    segments_changed = Signal()
    segment_activated = Signal(float)  # двойной клик: время начала сегмента

    MARGIN = 12
    TOP = 24
    BOTTOM = 10
    EDGE_PX = 7
    MIN_LEN = 0.10  # сек, минимальная длина при перетаскивании

    def __init__(self, parent=None):
        super().__init__(parent)
        self._plan: SegmentPlan | None = None
        self._duration: float = 0.0
        self._drag: tuple[int, str] | None = None   # (индекс, 'start'|'end')
        self._press: tuple[int, bool] | None = None  # (индекс, это_край)
        self.setMinimumHeight(100)
        self.setMouseTracking(True)

    # ---------------- публичное ----------------

    def set_plan(self, plan: SegmentPlan | None, duration: float) -> None:
        self._plan = plan
        self._duration = duration
        self.update()

    def clear(self) -> None:
        self.set_plan(None, 0.0)

    # ---------------- координаты ----------------

    def _t2x(self, t: float) -> int:
        w = self.width() - 2 * self.MARGIN
        return self.MARGIN + int(w * (t / self._duration)) if self._duration > 0 else self.MARGIN

    def _x2t(self, x: int) -> float:
        w = self.width() - 2 * self.MARGIN
        if w <= 0 or self._duration <= 0:
            return 0.0
        return max(0.0, min(self._duration, (x - self.MARGIN) / w * self._duration))

    def _seg_rect(self, i: int) -> QRect:
        s = self._plan.segments[i]
        x1, x2 = self._t2x(s.start), self._t2x(s.end)
        return QRect(x1, self.TOP, max(2, x2 - x1), self.height() - self.TOP - self.BOTTOM)

    # ---------------- отрисовка ----------------

    def paintEvent(self, ev) -> None:
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(30, 30, 34))
        if self._plan is None or self._duration <= 0:
            p.setPen(QColor(128, 128, 128))
            p.drawText(self.rect(), Qt.AlignCenter, "Сегменты появятся после «Анализировать»")
            return

        # Линейка времени.
        w = self.width() - 2 * self.MARGIN
        step = next((s for s in _TICK_STEPS if w / (self._duration / s) >= 55), 600.0)
        p.setPen(QColor(150, 150, 150))
        f = p.font()
        f.setPixelSize(10)
        p.setFont(f)
        t = 0.0
        while t <= self._duration + 1e-6:
            x = self._t2x(t)
            p.drawLine(x, self.TOP - 8, x, self.TOP - 2)
            p.drawText(x - 30, 2, 60, 14, Qt.AlignCenter, f"{t:.0f}с")
            t += step

        # Сегменты.
        for i in range(len(self._plan.segments)):
            s = self._plan.segments[i]
            r = self._seg_rect(i)
            color = QColor(76, 175, 80, 215) if s.enabled else QColor(90, 90, 96, 170)
            p.setPen(QPen(QColor(20, 20, 20), 1))
            p.setBrush(color)
            p.drawRect(r)
            p.setPen(QColor(255, 255, 255) if s.enabled else QColor(200, 200, 200))
            p.drawText(r, Qt.AlignCenter,
                       f"{s.start:.2f}–{s.end:.2f}\n{s.reason}"
                       + ("" if s.enabled else "\n[выкл]"))

    # ---------------- мышь ----------------

    def _edge_at(self, pos) -> tuple[int, str] | None:
        """Найти сегмент, у края которого кликнули."""
        for i in range(len(self._plan.segments)):
            r = self._seg_rect(i)
            if abs(pos.x() - r.left()) <= self.EDGE_PX and r.top() <= pos.y() <= r.bottom():
                return i, "start"
            if abs(pos.x() - r.right()) <= self.EDGE_PX and r.top() <= pos.y() <= r.bottom():
                return i, "end"
        return None

    def _seg_at(self, pos) -> int | None:
        for i in range(len(self._plan.segments)):
            if self._seg_rect(i).contains(pos):
                return i
        return None

    def mousePressEvent(self, ev) -> None:
        if self._plan is None:
            return
        edge = self._edge_at(ev.position().toPoint())
        if edge:
            self._drag = edge
            self._press = (edge[0], True)
        else:
            idx = self._seg_at(ev.position().toPoint())
            self._drag = None
            self._press = (idx, False) if idx is not None else None

    def mouseMoveEvent(self, ev) -> None:
        pos = ev.position().toPoint()

        if self._drag and self._plan:
            i, side = self._drag
            segs = self._plan.segments
            t = self._x2t(pos.x())
            s = segs[i]
            if side == "start":
                prev_end = segs[i - 1].end if i > 0 else 0.0
                s.start = max(prev_end + self.MIN_LEN, min(t, s.end - self.MIN_LEN))
            else:
                next_start = segs[i + 1].start if i + 1 < len(segs) else self._duration
                s.end = min(next_start - self.MIN_LEN, max(t, s.start + self.MIN_LEN))
            self.update()
            return

        # Просто наведение: курсор и подсказка.
        if self._plan:
            edge = self._edge_at(pos)
            self.setCursor(Qt.SizeHorCursor if edge else Qt.ArrowCursor)
            idx = self._seg_at(pos)
            if idx is not None:
                s = self._plan.segments[idx]
                self.setToolTip(
                    f"{s.start:.2f} – {s.end:.2f} с ({s.duration:.2f} с)"
                    + ("" if s.enabled else "  [выключен]"))
            else:
                self.setToolTip("")

    def mouseReleaseEvent(self, ev) -> None:
        if self._plan is None or self._press is None:
            self._drag = None
            self._press = None
            return
        i, was_edge = self._press
        self._press = None
        if self._drag:
            self._drag = None
            self.segments_changed.emit()
            return
        if not was_edge:  # обычный клик по телу — переключить
            self._plan.segments[i].enabled = not self._plan.segments[i].enabled
            self.update()
            self.segments_changed.emit()

    def mouseDoubleClickEvent(self, ev) -> None:
        if self._plan is None:
            return
        idx = self._seg_at(ev.position().toPoint())
        if idx is not None:
            self.segment_activated.emit(self._plan.segments[idx].start)

    def leaveEvent(self, ev) -> None:
        self.setCursor(Qt.ArrowCursor)
