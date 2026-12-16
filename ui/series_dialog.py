"""Диалог «Создать серию»: анализ -> таблица плана -> рендер всех клипов.

Один клик по кнопке в главном окне открывает диалог и сразу запускает
анализ (если готового нет) и план; таблица показывает номер клипа, диапазон
в исходнике, длительность, нижний кусок и старт музыки. Галочка включает/
выключает клип (план ресурсов при этом пересчитывается — таблица всегда
честная). Рендер идёт в фоновом потоке: общий прогресс (клип X из N) +
прогресс текущего клипа, отмена; ошибка одного клипа серию не останавливает.
"""

from __future__ import annotations

import random
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import Qt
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
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from config.settings import Settings
from core.analyzer import AnalysisResult
from core.bottom_pool import MODE_LABELS
from core.series import SeriesClipPlan, allocate_series, render_series
from ui.workers import SeriesPlanWorker, SeriesRenderWorker

_FILE_FILTER = "Видео (*.mp4 *.mov *.avi *.mkv *.webm)"

_COLS = ["✓", "№", "Диапазон в исходнике", "Длительность", "Нижнее видео", "Музыка"]


class SeriesDialog(QDialog):
    def __init__(self, cfg: Settings, main_video: str, bottom_files: list[str],
                 music_path: str | None, existing_analysis: AnalysisResult | None = None,
                 parent=None):
        super().__init__(parent)
        self.setWindowTitle("Создать серию клипов")
        self.resize(760, 620)
        self._cfg = cfg
        self._bottom_files = [f for f in (bottom_files or []) if Path(f).is_file()]
        self._music = music_path
        self._analysis = existing_analysis
        self._plans: list[SeriesClipPlan] = []
        self._enabled: list[bool] = []
        self._seed = random.randint(0, 2**31 - 1)  # стабильные перевыделения
        self._updating = False
        self._plan_worker = None
        self._render_worker = None

        lay = QVBoxLayout(self)

        form = QFormLayout()
        self.ed_source = QLineEdit(main_video)
        btn_src = QPushButton("Обзор…")
        btn_src.clicked.connect(self._pick_source)
        src_row = QHBoxLayout()
        src_row.addWidget(self.ed_source, stretch=1)
        src_row.addWidget(btn_src)
        form.addRow("Исходник:", src_row)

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

        # Пул нижних видео (из главного окна) — только справка.
        mode_label = MODE_LABELS.get(cfg.bottom_pool_mode, cfg.bottom_pool_mode)
        self.list_bottom = QListWidget()
        self.list_bottom.addItems(self._bottom_files)
        self.list_bottom.setMaximumHeight(64)
        lay.addWidget(QLabel(f"Пул нижних видео ({len(self._bottom_files)} шт., "
                             f"режим: {mode_label}):"))
        lay.addWidget(self.list_bottom)

        # План серии.
        self.btn_plan = QPushButton("Создать серию (анализ + план)")
        self.btn_plan.clicked.connect(self._plan)
        lay.addWidget(self.btn_plan)

        self.table = QTableWidget(0, len(_COLS))
        self.table.setHorizontalHeaderLabels(_COLS)
        self.table.verticalHeader().setVisible(False)
        self.table.setColumnWidth(0, 32)
        self.table.setColumnWidth(1, 40)
        self.table.setColumnWidth(2, 170)
        self.table.setColumnWidth(3, 90)
        self.table.setColumnWidth(4, 210)
        self.table.itemChanged.connect(self._on_item_changed)
        lay.addWidget(self.table, stretch=1)

        dir_row = QHBoxLayout()
        dir_row.addWidget(QLabel("Папка результата:"))
        self.ed_out = QLineEdit(str(Path(main_video).parent if main_video else Path.home()))
        btn_dir = QPushButton("Обзор…")
        btn_dir.clicked.connect(self._pick_dir)
        dir_row.addWidget(self.ed_out, stretch=1)
        dir_row.addWidget(btn_dir)
        lay.addLayout(dir_row)

        self.btn_render = QPushButton("Рендерить серию")
        self.btn_render.setEnabled(False)
        self.btn_render.clicked.connect(self._render)
        lay.addWidget(self.btn_render)

        self.bar_overall = QProgressBar()
        self.bar_current = QProgressBar()
        self.bar_overall.hide()
        self.bar_current.hide()
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        lay.addWidget(QLabel("Общий прогресс:"))
        lay.addWidget(self.bar_overall)
        lay.addWidget(QLabel("Текущий клип:"))
        lay.addWidget(self.bar_current)
        lay.addWidget(self.log_view, stretch=1)

        hint = QLabel("Стиль субтитров и разделитель — из главного окна. "
                      "Субтитры каждого клипа считаются от его начала.")
        hint.setStyleSheet("color:#888;")
        lay.addWidget(hint)

        # «Всё за один клик»: анализ+план стартуют сразу при открытии.
        if Path(self.ed_source.text()).is_file():
            self._plan()

    # ---------------- планирование ----------------

    def _pick_source(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Исходное видео", "", _FILE_FILTER)
        if path:
            self.ed_source.setText(path)
            self._analysis = None
            self._plans = []
            self.table.setRowCount(0)
            self.btn_render.setEnabled(False)

    def _pick_dir(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Папка результата")
        if d:
            self.ed_out.setText(d)

    def _cfg_for_series(self) -> Settings:
        return replace(
            self._cfg,
            series_clip_duration=self.spin_duration.value(),
            series_tolerance=self.spin_tolerance.value(),
            series_min_last=self.spin_min_last.value(),
            series_merge_last=self.chk_merge.isChecked(),
        )

    def _plan(self) -> None:
        source = self.ed_source.text().strip()
        if not Path(source).is_file():
            self._log("Укажите существующее исходное видео.")
            return
        self.btn_plan.setEnabled(False)
        self.bar_current.show()
        self._log("Анализ и планирование…")
        self._plan_worker = SeriesPlanWorker(
            source, self._cfg_for_series(), self._bottom_files, self._music,
            seed=self._seed, analysis=self._analysis)
        self._plan_worker.progress.connect(
            lambda f, l: (self.bar_current.setValue(int(f * 100)), self._log(l)))
        self._plan_worker.finished_ok.connect(self._on_planned)
        self._plan_worker.failed.connect(self._on_failed)
        self._plan_worker.finished.connect(self._plan_cleanup)
        self._plan_worker.start()

    def _plan_cleanup(self) -> None:
        self._plan_worker = None
        self.btn_plan.setEnabled(True)

    def _on_planned(self, payload) -> None:
        self._analysis, self._plans = payload
        self._enabled = [p.enabled for p in self._plans]
        self.bar_current.hide()
        self._fill_table()
        self.btn_render.setEnabled(any(p.enabled for p in self._plans))
        self.btn_render.setText(f"Рендерить серию ({sum(self._enabled)} клипов)")
        self._log(f"План: {len(self._plans)} клипов. "
                  "Галочками отключите лишние и нажмите «Рендерить серию».")

    def _fill_table(self) -> None:
        self._updating = True
        self.table.setRowCount(len(self._plans))
        for r, p in enumerate(self._plans):
            chk = QTableWidgetItem()
            chk.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            chk.setCheckState(Qt.Checked if p.enabled else Qt.Unchecked)
            self.table.setItem(r, 0, chk)
            vals = [
                str(p.index),
                f"{p.source_start:.1f} – {p.source_end:.1f} с",
                f"{p.duration:.1f} с",
                (f"{Path(p.bottom_file).name} @ {p.bottom_start:.0f} с"
                 + (" (цикл)" if p.bottom_loop else "")) if p.bottom_file else "—",
                (("с " + (f"{p.music_start:.0f} с" if not p.music_loop
                          else f"{p.music_start:.0f} с (цикл)"))
                 if self._music else "нет музыки") if p.enabled else "—",
            ]
            for c, v in enumerate(vals, start=1):
                item = QTableWidgetItem(v)
                item.setFlags(Qt.ItemIsSelectable | Qt.ItemIsEnabled)
                self.table.setItem(r, c, item)
        self._updating = False

    def _on_item_changed(self, item) -> None:
        if self._updating:
            return
        r = item.row()
        if not (0 <= r < len(self._plans)):
            return
        self._enabled[r] = item.checkState() == Qt.Checked
        # Перевыделение ресурсов: непрерывность нижнего/музыки — по включённым.
        try:
            self._plans = allocate_series(
                self._analysis, self._cfg_for_series(), self._bottom_files,
                self._music, enabled=self._enabled, seed=self._seed)
        except Exception as e:  # noqa: BLE001
            self._log(f"Ошибка пересчёта плана: {e}")
            return
        self._fill_table()
        n = sum(1 for p in self._plans if p.enabled)
        self.btn_render.setEnabled(n > 0)
        self.btn_render.setText(f"Рендерить серию ({n} клипов)")

    # ---------------- рендер ----------------

    def _render(self) -> None:
        if self._analysis is None or not any(p.enabled for p in self._plans):
            return
        self.btn_render.setEnabled(False)
        self.btn_plan.setEnabled(False)
        self.bar_overall.show()
        self.bar_current.show()
        self._log("Рендер серии…")
        self._render_worker = SeriesRenderWorker(
            self.ed_source.text().strip(), self._plans, self._analysis.words,
            self._music, self._cfg_for_series(), self.ed_out.text().strip())
        self._render_worker.progress.connect(self._on_render_progress)
        self._render_worker.finished_ok.connect(self._on_rendered)
        self._render_worker.failed.connect(self._on_failed)
        self._render_worker.cancelled.connect(lambda: self._log("Отменено. "
                                                                "Готовые клипы сохранены."))
        self._render_worker.finished.connect(self._render_cleanup)
        self._render_worker.start()

    def _on_render_progress(self, frac: float, label: str) -> None:
        n = max(1, sum(1 for p in self._plans if p.enabled))
        self.bar_overall.setValue(int(frac * 100))
        self.bar_current.setValue(int((frac * n - int(frac * n)) * 100))
        self._log(label)

    def _on_rendered(self, results) -> None:
        ok = [r for r in results if r.ok]
        bad = [r for r in results if not r.ok]
        self._log(f"Готово: {len(ok)} клипов, ошибок/пропущено: {len(bad)}.")
        for r in results:
            mark = "OK" if r.ok else f"НЕ УДАЛОСЬ ({r.message})"
            self._log(f"  Клип {r.index}: {mark}"
                      + (f" -> {r.path}" if r.path else ""))
        if any(r.ok for r in results):
            self.btn_render.setText("Рендерить ещё раз")

    def _render_cleanup(self) -> None:
        self._render_worker = None
        self.btn_render.setEnabled(any(p.enabled for p in self._plans))
        self.btn_plan.setEnabled(True)

    def _on_failed(self, msg: str) -> None:
        self._log(f"Ошибка: {msg}")

    def reject(self) -> None:  # Esc/крестик: отменяем текущий рендер
        if self._render_worker is not None and self._render_worker.isRunning():
            self._render_worker.cancel()
        super().reject()

    def _log(self, text: str) -> None:
        self.log_view.appendPlainText(text)
