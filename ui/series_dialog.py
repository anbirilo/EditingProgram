"""Диалог «Серия клипов»: один длинный исходник -> серия коротких клипов.

Настройки нарезки здесь (они относятся к задаче, а не к общим настройкам);
стиль субтитров, музыка и параметры рендера берутся из главного окна.
Рендер каждого клипа — общий пайплайн core.export, анализ — один раз
на весь исходник (core.series).
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
)

from config.settings import Settings
from core.bottom_pool import MODE_LABELS
from ui.workers import SeriesWorker

_FILE_FILTER = "Видео (*.mp4 *.mov *.avi *.mkv *.webm)"


class SeriesDialog(QDialog):
    def __init__(self, cfg: Settings, main_video: str, bottom_files: list[str],
                 music_path: str | None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Серия клипов из одного видео")
        self.resize(620, 500)
        self._cfg = cfg
        self._bottom_files = [f for f in (bottom_files or []) if Path(f).is_file()]
        self._music = music_path
        self._worker = None

        lay = QVBoxLayout(self)

        form = QFormLayout()
        self.ed_source = QLineEdit(main_video)
        btn_src = QPushButton("Обзор…")
        btn_src.clicked.connect(self._pick_source)
        src_row = QHBoxLayout()
        src_row.addWidget(self.ed_source, stretch=1)
        src_row.addWidget(btn_src)
        form.addRow("Исходник:", src_row)

        self.list_bottom = QListWidget()
        self.list_bottom.addItems(self._bottom_files)
        self.list_bottom.setMaximumHeight(72)
        mode_label = MODE_LABELS.get(cfg.bottom_pool_mode, cfg.bottom_pool_mode)
        form.addRow(f"Пул нижних видео (режим: {mode_label}):", self.list_bottom)

        self.spin_duration = QDoubleSpinBox()
        self.spin_duration.setRange(5.0, 600.0)
        self.spin_duration.setDecimals(0)
        self.spin_duration.setSuffix(" с")
        self.spin_duration.setValue(cfg.series_clip_duration)
        form.addRow("Длительность клипа:", self.spin_duration)

        self.spin_tolerance = QDoubleSpinBox()
        self.spin_tolerance.setRange(0.0, 120.0)
        self.spin_tolerance.setDecimals(0)
        self.spin_tolerance.setSuffix(" с")
        self.spin_tolerance.setValue(cfg.series_tolerance)
        form.addRow("Допустимое отклонение ±:", self.spin_tolerance)

        self.spin_min_last = QDoubleSpinBox()
        self.spin_min_last.setRange(0.0, 600.0)
        self.spin_min_last.setDecimals(0)
        self.spin_min_last.setSuffix(" с")
        self.spin_min_last.setValue(cfg.series_min_last)
        form.addRow("Мин. длина последнего клипа:", self.spin_min_last)

        self.chk_merge = QCheckBox("Короткий последний клик присоединить к предыдущему")
        self.chk_merge.setChecked(cfg.series_merge_last)
        form.addRow("", self.chk_merge)
        lay.addLayout(form)

        dir_row = QHBoxLayout()
        dir_row.addWidget(QLabel("Папка результата:"))
        self.ed_out = QLineEdit(str(Path(main_video).parent if main_video else Path.home()))
        btn_dir = QPushButton("Обзор…")
        btn_dir.clicked.connect(self._pick_dir)
        dir_row.addWidget(self.ed_out, stretch=1)
        dir_row.addWidget(btn_dir)
        lay.addLayout(dir_row)

        self.bar = QProgressBar()
        self.bar.hide()
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.btn_run = QPushButton("Нарезать и отрендерить")
        self.btn_run.clicked.connect(self._run)

        lay.addWidget(self.bar)
        lay.addWidget(self.log_view, stretch=1)
        lay.addWidget(self.btn_run)

        hint = QLabel("Стиль субтитров, нижнее видео и музыка — из главного окна.\n"
                      "Анализ выполняется один раз на весь исходник.")
        hint.setStyleSheet("color:#888;")
        lay.addWidget(hint)

    # ---------------- выбор ----------------

    def _pick_source(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Исходное видео", "", _FILE_FILTER)
        if path:
            self.ed_source.setText(path)

    def _pick_dir(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Папка результата")
        if d:
            self.ed_out.setText(d)

    # ---------------- запуск ----------------

    def _run(self) -> None:
        source = self.ed_source.text().strip()
        if not Path(source).is_file():
            self._log("Укажите существующее исходное видео.")
            return

        from dataclasses import replace

        cfg = replace(
            self._cfg,
            series_clip_duration=self.spin_duration.value(),
            series_tolerance=self.spin_tolerance.value(),
            series_min_last=self.spin_min_last.value(),
            series_merge_last=self.chk_merge.isChecked(),
        )
        self.btn_run.setEnabled(False)
        self.bar.show()
        self._worker = SeriesWorker(source, self._bottom_files, self._music,
                                    cfg, self.ed_out.text().strip())
        self._worker.progress.connect(self._on_progress)
        self._worker.finished_ok.connect(self._on_done)
        self._worker.failed.connect(self._on_failed)
        self._worker.cancelled.connect(self._on_cancelled)
        self._worker.finished.connect(self._cleanup)
        self._worker.start()

    def reject(self) -> None:  # Esc/крестик во время работы = отмена
        if self._worker is not None and self._worker.isRunning():
            self._worker.cancel()
        super().reject()

    # ---------------- колбэки ----------------

    def _on_progress(self, frac: float, label: str) -> None:
        self.bar.setValue(int(frac * 100))
        self._log(label)

    def _on_done(self, paths) -> None:
        self._log(f"Готово: {len(paths)} клипов.")
        for p in paths:
            self._log(f"  {p}")

    def _on_failed(self, msg: str) -> None:
        self._log(f"Ошибка: {msg}")

    def _on_cancelled(self) -> None:
        self._log("Отменено.")

    def _cleanup(self) -> None:
        self._worker = None
        self.btn_run.setEnabled(True)

    def _log(self, text: str) -> None:
        self.log_view.appendPlainText(text)
