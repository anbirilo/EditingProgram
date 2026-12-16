"""Панель настроек: пороги нарезки, стиль субтитров, музыка, размытие.

Все значения читаются из/пишутся в config.settings.Settings — в коде
никаких магических чисел. Пресеты сохраняет/загружает MainWindow
через config.settings.save/load_settings (JSON).
"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QColorDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSlider,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from config.settings import Settings
from core.bottom_pool import MODE_LABELS


class ColorButton(QPushButton):
    """Кнопка-цвет: показывает текущий #RRGGBB, по клику — QColorDialog."""

    changed = Signal(str)

    def __init__(self, color: str, parent=None):
        super().__init__(parent)
        self._color = color
        self.clicked.connect(self._pick)
        self._sync()

    def _sync(self) -> None:
        self.setText(self._color)
        self.setStyleSheet(f"background-color: {self._color}; min-width: 72px;")

    def color(self) -> str:
        return self._color

    def set_color(self, c: str) -> None:
        self._color = c
        self._sync()

    def _pick(self) -> None:
        c = QColorDialog.getColor(QColor(self._color), self, "Цвет")
        if c.isValid():
            self.set_color(c.name())
            self.changed.emit(self._color)


class SettingsPanel(QWidget):
    """Форма настроек поверх Settings. apply_to -> Settings, load_from -> виджеты."""

    presets_save_requested = Signal()
    presets_load_requested = Signal()

    def __init__(self, cfg: Settings, parent=None):
        super().__init__(parent)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)

        # --- Кодирование ---
        g0 = QGroupBox("Кодирование")
        f0 = QFormLayout(g0)
        self.encoder = QComboBox()
        self.encoder.addItem("Авто (NVENC/QSV, иначе CPU)", "auto")
        self.encoder.addItem("libx264 (CPU)", "libx264")
        self.encoder.addItem("h264_nvenc (NVIDIA)", "h264_nvenc")
        self.encoder.addItem("h264_qsv (Intel)", "h264_qsv")
        idx = self.encoder.findData((cfg.encoder or "auto").lower())
        self.encoder.setCurrentIndex(max(0, idx))
        f0.addRow("Кодировщик", self.encoder)
        root.addWidget(g0)

        # --- Нарезка ---
        g1 = QGroupBox("Нарезка")
        f1 = QFormLayout(g1)
        self.target_duration = self._spin(5, 600, int(cfg.target_duration), f1, "Целевая длительность, с")
        self.silence_min_duration = self._dspin(0.1, 5.0, cfg.silence_min_duration, 0.05, f1, "Мин. пауза, с")
        self.silence_threshold_db = self._dspin(-70, -5, cfg.silence_threshold_db, 1, f1, "Порог тишины, dBFS")
        self.motion_threshold = self._dspin(0.1, 20.0, cfg.motion_threshold, 0.1, f1, "Порог движения (0-255)")
        self.min_segment_len = self._dspin(0.1, 10.0, cfg.min_segment_len, 0.1, f1, "Мин. длина сегмента, с")
        root.addWidget(g1)

        # --- Субтитры ---
        g2 = QGroupBox("Субтитры")
        f2 = QFormLayout(g2)
        self.subtitle_font = QLineEdit(cfg.subtitle_font)
        f2.addRow("Шрифт", self.subtitle_font)
        self.subtitle_font_size = self._spin(20, 200, cfg.subtitle_font_size, f2, "Размер шрифта")
        self.subtitle_words = self._spin(1, 4, cfg.subtitle_words, f2, "Слов на экране")
        self.subtitle_text_color = ColorButton(cfg.subtitle_text_color)
        self.subtitle_highlight_color = ColorButton(cfg.subtitle_highlight_color)
        f2.addRow("Цвет текста", self.subtitle_text_color)
        f2.addRow("Цвет слова", self.subtitle_highlight_color)
        self.subtitle_outline_width = self._dspin(0, 12.0, cfg.subtitle_outline_width, 0.5, f2, "Обводка")
        self.subtitle_margin_v = self._spin(0, cfg.out_height, cfg.subtitle_margin_v, f2, "Отступ над стыком, px")
        root.addWidget(g2)

        # --- Музыка и разделитель ---
        g3 = QGroupBox("Музыка и разделитель")
        f3 = QFormLayout(g3)
        self.music_volume = self._slider(0, 100, int(cfg.music_volume * 100), f3, "Громкость музыки, %")
        self.music_fade_in = self._dspin(0, 10.0, cfg.music_fade_in, 0.1, f3, "Fade in, с")
        self.music_fade_out = self._dspin(0, 10.0, cfg.music_fade_out, 0.1, f3, "Fade out, с")
        self.ducking_threshold_db = self._dspin(-50, -5, cfg.ducking_threshold_db, 1, f3, "Ducking: порог, dBFS")
        self.ducking_ratio = self._dspin(1, 20.0, cfg.ducking_ratio, 0.5, f3, "Ducking: сила (ratio)")
        self.divider_enabled = QCheckBox("Разделитель")
        self.divider_enabled.setChecked(cfg.divider_enabled)
        f3.addRow("", self.divider_enabled)
        self.divider_height = self._spin(0, 100, cfg.divider_height, f3, "Толщина разделителя, px")
        self.divider_color = ColorButton(cfg.divider_color)
        f3.addRow("Цвет разделителя", self.divider_color)
        root.addWidget(g3)

        # --- Пул нижних видео ---
        g4 = QGroupBox("Пул нижних видео (для серии клипов)")
        f4 = QFormLayout(g4)
        self.bottom_pool_mode = QComboBox()
        for mode, label in MODE_LABELS.items():
            self.bottom_pool_mode.addItem(label, mode)
        idx = self.bottom_pool_mode.findData(cfg.bottom_pool_mode)
        self.bottom_pool_mode.setCurrentIndex(max(0, idx))
        f4.addRow("Режим", self.bottom_pool_mode)
        self.music_series_mode = QComboBox()
        self.music_series_mode.addItem("Продолжать трек по клипам", "continue")
        self.music_series_mode.addItem("Случайный фрагмент на клип", "random")
        idx = self.music_series_mode.findData(cfg.music_series_mode)
        self.music_series_mode.setCurrentIndex(max(0, idx))
        f4.addRow("Музыка в серии", self.music_series_mode)
        root.addWidget(g4)

        # --- Пресеты ---
        row = QHBoxLayout()
        btn_save = QPushButton("Сохранить пресет…")
        btn_load = QPushButton("Загрузить пресет…")
        btn_save.clicked.connect(self.presets_save_requested.emit)
        btn_load.clicked.connect(self.presets_load_requested.emit)
        row.addWidget(btn_save)
        row.addWidget(btn_load)
        root.addLayout(row)
        root.addStretch(1)

    # ---------------- фабрики виджетов ----------------

    def _spin(self, lo: int, hi: int, val: int, form: QFormLayout, title: str) -> QSpinBox:
        w = QSpinBox()
        w.setRange(lo, hi)
        w.setValue(val)
        form.addRow(title, w)
        return w

    def _dspin(self, lo: float, hi: float, val: float, step: float,
               form: QFormLayout, title: str) -> QDoubleSpinBox:
        w = QDoubleSpinBox()
        w.setRange(lo, hi)
        w.setDecimals(2)
        w.setSingleStep(step)
        w.setValue(val)
        form.addRow(title, w)
        return w

    def _slider(self, lo: int, hi: int, val: int, form: QFormLayout, title: str) -> QWidget:
        slider = QSlider(Qt.Horizontal)
        slider.setRange(lo, hi)
        slider.setValue(val)
        label = QLabel(str(val))
        label.setMinimumWidth(36)
        slider.valueChanged.connect(label.setNum)
        box = QWidget()
        lay = QHBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(slider, stretch=1)
        lay.addWidget(label)
        form.addRow(title, box)
        return slider

    # ---------------- синхронизация с Settings ----------------

    def apply_to(self, cfg: Settings) -> Settings:
        """Скопировать значения виджетов в cfg и вернуть его же (для цепочки)."""
        cfg.encoder = self.encoder.currentData()
        cfg.target_duration = float(self.target_duration.value())
        cfg.silence_min_duration = float(self.silence_min_duration.value())
        cfg.silence_threshold_db = float(self.silence_threshold_db.value())
        cfg.motion_threshold = float(self.motion_threshold.value())
        cfg.min_segment_len = float(self.min_segment_len.value())

        cfg.subtitle_font = self.subtitle_font.text().strip() or "Arial"
        cfg.subtitle_font_size = int(self.subtitle_font_size.value())
        cfg.subtitle_words = int(self.subtitle_words.value())
        cfg.subtitle_text_color = self.subtitle_text_color.color()
        cfg.subtitle_highlight_color = self.subtitle_highlight_color.color()
        cfg.subtitle_outline_width = float(self.subtitle_outline_width.value())
        cfg.subtitle_margin_v = int(self.subtitle_margin_v.value())

        cfg.music_volume = self.music_volume.value() / 100.0
        cfg.music_fade_in = float(self.music_fade_in.value())
        cfg.music_fade_out = float(self.music_fade_out.value())
        cfg.ducking_threshold_db = float(self.ducking_threshold_db.value())
        cfg.ducking_ratio = float(self.ducking_ratio.value())
        cfg.divider_enabled = self.divider_enabled.isChecked()
        cfg.divider_height = int(self.divider_height.value())
        cfg.divider_color = self.divider_color.color()
        cfg.bottom_pool_mode = self.bottom_pool_mode.currentData()
        cfg.music_series_mode = self.music_series_mode.currentData()
        return cfg

    def load_from(self, cfg: Settings) -> None:
        """Обновить виджеты из cfg."""
        idx = self.encoder.findData((cfg.encoder or "auto").lower())
        self.encoder.setCurrentIndex(max(0, idx))
        self.target_duration.setValue(int(cfg.target_duration))
        self.silence_min_duration.setValue(cfg.silence_min_duration)
        self.silence_threshold_db.setValue(cfg.silence_threshold_db)
        self.motion_threshold.setValue(cfg.motion_threshold)
        self.min_segment_len.setValue(cfg.min_segment_len)

        self.subtitle_font.setText(cfg.subtitle_font)
        self.subtitle_font_size.setValue(cfg.subtitle_font_size)
        self.subtitle_words.setValue(cfg.subtitle_words)
        self.subtitle_text_color.set_color(cfg.subtitle_text_color)
        self.subtitle_highlight_color.set_color(cfg.subtitle_highlight_color)
        self.subtitle_outline_width.setValue(cfg.subtitle_outline_width)
        self.subtitle_margin_v.setValue(cfg.subtitle_margin_v)

        self.music_volume.setValue(int(cfg.music_volume * 100))
        self.music_fade_in.setValue(cfg.music_fade_in)
        self.music_fade_out.setValue(cfg.music_fade_out)
        self.ducking_threshold_db.setValue(cfg.ducking_threshold_db)
        self.ducking_ratio.setValue(cfg.ducking_ratio)
        self.divider_enabled.setChecked(cfg.divider_enabled)
        self.divider_height.setValue(cfg.divider_height)
        self.divider_color.set_color(cfg.divider_color)
        idx = self.bottom_pool_mode.findData(cfg.bottom_pool_mode)
        self.bottom_pool_mode.setCurrentIndex(max(0, idx))
        idx = self.music_series_mode.findData(cfg.music_series_mode)
        self.music_series_mode.setCurrentIndex(max(0, idx))
