"""Главное окно приложения (Этап 5).

Слева — файлы, действия и панель настроек; справа — превью основного
видео; снизу — таймлайн сегментов. Тяжёлая работа живёт в QThread
(ui.workers), окно только принимает сигналы и рисует.
"""

from __future__ import annotations

import logging
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QProgressDialog,
    QScrollArea,
    QStatusBar,
    QVBoxLayout,
    QWidget,
)

from config.settings import Settings, load_settings, save_settings
from core.segments import SegmentPlan
from ui.preview_widget import PreviewWidget
from ui.settings_panel import SettingsPanel
from ui.timeline_widget import TimelineWidget
from ui.workers import AnalyzeWorker, ExportWorker

log = logging.getLogger(__name__)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("VerticalCut — вертикальные шортсы 9:16")
        self.cfg = Settings()
        self._analysis = None            # core.analyzer.AnalysisResult
        self._analysis_cfg = None        # конфиг, с которым делался анализ
        self._plan: SegmentPlan | None = None
        self._worker: AnalyzeWorker | ExportWorker | None = None

        self._build_ui()
        self._update_actions()

    # ---------------- построение интерфейса ----------------

    def _build_ui(self) -> None:
        central = QWidget()
        root = QHBoxLayout(central)

        # ---- Левая колонка: файлы, действия, настройки ----
        left = QWidget()
        left.setMaximumWidth(400)
        left_lay = QVBoxLayout(left)

        g_files = QGroupBox("Файлы")
        fl = QVBoxLayout(g_files)
        self.ed_main, row = self._file_row(fl, "Основное видео (*.mp4 *.mov *.avi *.mkv *.webm)")

        fl.addWidget(QLabel("Нижние видео — пул для серии "
                            "(одиночный экспорт берёт первое):"))
        self.bottom_list = QListWidget()
        self.bottom_list.setSelectionMode(QListWidget.ExtendedSelection)
        self.bottom_list.setMaximumHeight(96)
        fl.addWidget(self.bottom_list)
        brow = QHBoxLayout()
        btn_add_bottom = QPushButton("Добавить…")
        btn_del_bottom = QPushButton("Убрать")
        btn_up = QPushButton("↑")
        btn_down = QPushButton("↓")
        btn_add_bottom.clicked.connect(self._add_bottom)
        btn_del_bottom.clicked.connect(self._del_bottom)
        btn_up.clicked.connect(lambda: self._move_bottom(-1))
        btn_down.clicked.connect(lambda: self._move_bottom(1))
        for b in (btn_add_bottom, btn_del_bottom, btn_up, btn_down):
            brow.addWidget(b)
        self._bottom_buttons = (btn_add_bottom, btn_del_bottom, btn_up, btn_down)
        fl.addLayout(brow)

        self.ed_music, row = self._file_row(fl, "Музыка (необязательно) (*.mp3 *.wav *.m4a *.flac *.ogg)")
        left_lay.addWidget(g_files)

        g_act = QGroupBox("Действия")
        al = QVBoxLayout(g_act)
        self.btn_analyze = QPushButton("Анализировать")
        self.btn_export = QPushButton("Экспорт…")
        self.btn_batch = QPushButton("Пакетная обработка…")
        self.btn_series = QPushButton("Создать серию…")
        self.btn_analyze.clicked.connect(self._on_analyze)
        self.btn_export.clicked.connect(self._on_export)
        self.btn_batch.clicked.connect(self._on_batch)
        self.btn_series.clicked.connect(self._on_series)
        al.addWidget(self.btn_analyze)
        al.addWidget(self.btn_export)
        al.addWidget(self.btn_batch)
        al.addWidget(self.btn_series)
        left_lay.addWidget(g_act)

        self._settings_panel = SettingsPanel(self.cfg)
        self._settings_panel.presets_save_requested.connect(self._on_preset_save)
        self._settings_panel.presets_load_requested.connect(self._on_preset_load)
        left_lay.addWidget(self._settings_panel)

        scroll = QScrollArea()
        scroll.setWidget(left)
        scroll.setWidgetResizable(True)
        scroll.setMaximumWidth(420)

        # ---- Правая часть: превью + таймлайн ----
        right = QWidget()
        right_lay = QVBoxLayout(right)
        self.preview = PreviewWidget()
        self.timeline = TimelineWidget()
        self.timeline.segments_changed.connect(self._on_segments_changed)
        self.timeline.segment_activated.connect(self.preview.jump_to)
        hint = QLabel("Клик по сегменту — вкл/выкл; края тянутся; двойной клик — показать кадр")
        hint.setAlignment(Qt.AlignCenter)
        hint.setStyleSheet("color:#888;")
        right_lay.addWidget(self.preview, stretch=1)
        right_lay.addWidget(self.timeline)
        right_lay.addWidget(hint)

        root.addWidget(scroll)
        root.addWidget(right, stretch=1)
        self.setCentralWidget(central)

        # Статус-бар с прогрессом.
        self._bar = QProgressBar()
        self._bar.setFixedWidth(280)
        self._bar.hide()
        self.statusBar().addPermanentWidget(self._bar)
        self.statusBar().showMessage("Готово")

        # Пересчитываем доступность кнопок при изменении путей.
        self.ed_main.textChanged.connect(self._update_actions)
        self.ed_main.textChanged.connect(self._on_main_changed)

    def _file_row(self, layout: QVBoxLayout, caption: str) -> tuple[QLineEdit, QHBoxLayout]:
        label = QLabel(caption)
        edit = QLineEdit()
        edit.setPlaceholderText("Путь к файлу…")
        btn = QPushButton("Обзор…")

        row = QHBoxLayout()
        row.addWidget(edit, stretch=1)
        row.addWidget(btn)
        layout.addWidget(label)
        layout.addLayout(row)

        def browse() -> None:
            path, _ = QFileDialog.getOpenFileName(self, caption, "", caption)
            if path:
                edit.setText(path)

        btn.clicked.connect(browse)
        return edit, row

    # ---------------- список нижних видео ----------------

    def _add_bottom(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(
            self, "Добавить нижние видео", "",
            "Видео (*.mp4 *.mov *.avi *.mkv *.webm)")
        self.bottom_list.addItems(files)

    def _del_bottom(self) -> None:
        for item in self.bottom_list.selectedItems():
            self.bottom_list.takeItem(self.bottom_list.row(item))

    def _move_bottom(self, delta: int) -> None:
        rows = sorted(self.bottom_list.row(i) for i in self.bottom_list.selectedItems())
        order = rows if delta < 0 else reversed(rows)
        for r in order:
            target = r + delta
            if 0 <= target < self.bottom_list.count():
                item = self.bottom_list.takeItem(r)
                self.bottom_list.insertItem(target, item)
                item.setSelected(True)

    def _bottom_files(self) -> list[str]:
        """Путь всех нижних видео из списка (по порядку)."""
        return [self.bottom_list.item(i).text()
                for i in range(self.bottom_list.count())]

    # ---------------- анализ ----------------

    def _on_main_changed(self) -> None:
        """Сменился исходник — прошлый анализ недействителен."""
        self._analysis = None
        self._analysis_cfg = None
        self._plan = None
        self.timeline.clear()
        self.preview.set_video(self.ed_main.text() or None)

    def _update_actions(self) -> None:
        has_main = Path(self.ed_main.text()).is_file() if self.ed_main.text() else False
        busy = self._worker is None
        self.btn_analyze.setEnabled(has_main and busy)
        self.btn_export.setEnabled(has_main and self._plan is not None and busy)
        self.btn_batch.setEnabled(busy)
        self.btn_series.setEnabled(has_main and busy)

    def _set_busy(self, busy: bool) -> None:
        for w in (self.btn_analyze, self.btn_export, self.btn_batch, self.btn_series,
                  self.timeline, self._settings_panel,
                  self.ed_main, self.ed_music, self.bottom_list,
                  *self._bottom_buttons):
            w.setEnabled(not busy)
        self._bar.setVisible(busy)

    def _on_analyze(self) -> None:
        main = self.ed_main.text()
        if not Path(main).is_file():
            QMessageBox.warning(self, "Нет файла", "Укажите существующее основное видео.")
            return

        self.cfg = self._settings_panel.apply_to(self.cfg)
        self._analysis_cfg = replace(self.cfg)
        worker = AnalyzeWorker(main, self._analysis_cfg)
        worker.progress.connect(self._on_progress)
        worker.finished_ok.connect(self._on_analyzed)
        worker.failed.connect(self._on_failed)
        worker.finished.connect(lambda: self._on_worker_done("Анализ"))
        self._worker = worker
        self._set_busy(True)
        self.statusBar().showMessage("Анализ… (первый запуск скачивает whisper-модель)")
        worker.start()

    def _on_analyzed(self, result) -> None:
        self._analysis = result
        self._plan = result.to_plan()
        self.timeline.set_plan(self._plan, result.info.duration)
        total = self._plan.total_duration
        self.statusBar().showMessage(
            f"Сегментов: {len(self._plan.segments)}, итого {total:.1f} с "
            f"(цель {self.cfg.target_duration:.0f} с). Правьте их в таймлайне.")
        self._update_actions()

    # ---------------- экспорт ----------------

    def _on_export(self) -> None:
        if self._plan is None or not self._plan.segments:
            QMessageBox.warning(self, "Нечего экспортировать", "Сначала запустите анализ.")
            return
        bottoms = [f for f in self._bottom_files() if Path(f).is_file()]
        if not bottoms:
            QMessageBox.warning(self, "Нет нижнего видео",
                                "Добавьте хотя бы одно нижнее видео в списке слева.")
            return
        main = Path(self.ed_main.text())
        default_out = str(main.with_name(f"{main.stem}_vertical.mp4"))
        out, _ = QFileDialog.getSaveFileName(self, "Куда сохранить ролик", default_out,
                                             "Видео (*.mp4)")
        if not out:
            return

        self.cfg = self._settings_panel.apply_to(self.cfg)
        worker = ExportWorker(
            main_video=str(main),
            bottom_video=bottoms[0],   # одиночный экспорт использует первое видео пула
            music_path=self.ed_music.text() or None,
            plan=self._plan,
            words=self._analysis.words if self._analysis else [],
            cfg=replace(self.cfg),
            out_path=out,
        )
        worker.progress.connect(self._on_progress)
        worker.finished_ok.connect(self._on_exported)
        worker.failed.connect(self._on_failed)
        worker.cancelled.connect(self._on_cancelled)
        worker.finished.connect(lambda: self._on_worker_done("Экспорт"))
        self._worker = worker
        self._set_busy(True)

        # Диалог прогресса: кнопка «Отмена» -> worker.cancel() -> ffmpeg терминируется.
        self._dlg = QProgressDialog("Рендер…", "Отмена", 0, 100, self)
        self._dlg.setWindowTitle("Экспорт")
        self._dlg.setWindowModality(Qt.WindowModal)  # блокирует окно, но не поток UI
        self._dlg.setMinimumDuration(0)
        self._dlg.setValue(0)
        self._dlg.canceled.connect(worker.cancel)
        worker.progress.connect(self._update_progress_dialog)
        worker.cancelled.connect(self._dlg.close)
        worker.failed.connect(self._dlg.close)
        self._dlg.show()
        worker.start()

    def _update_progress_dialog(self, frac: float, label: str) -> None:
        """100% закрывает QProgressDialog автоматически."""
        self._dlg.setLabelText(f"{label}…")
        self._dlg.setValue(int(frac * 100))

    def _on_exported(self, path: str) -> None:
        self.statusBar().showMessage(f"Готово: {path}", 15000)
        QMessageBox.information(self, "Экспорт завершён", f"Ролик сохранён:\n{path}")

    # ---------------- пакетная обработка ----------------

    def _on_batch(self) -> None:
        from ui.batch_dialog import BatchDialog

        bottoms = [f for f in self._bottom_files() if Path(f).is_file()]
        self.cfg = self._settings_panel.apply_to(self.cfg)
        dlg = BatchDialog(replace(self.cfg), bottoms[0] if bottoms else "",
                          self.ed_music.text() or None, self)
        dlg.exec()

    # ---------------- серия клипов ----------------

    def _on_series(self) -> None:
        from ui.series_dialog import SeriesDialog

        main = self.ed_main.text()
        if not Path(main).is_file():
            QMessageBox.warning(self, "Нет файла", "Укажите существующее основное видео.")
            return
        self.cfg = self._settings_panel.apply_to(self.cfg)
        # Готовый анализ переиспользуем, только если он полный (без усечения
        # по целевой длительности) и сделан для этого же файла.
        existing = None
        if (self._analysis is not None and self._analysis_cfg is not None
                and self._analysis_cfg.target_duration == 0
                and Path(self._analysis.info.path) == Path(main)):
            existing = self._analysis
        dlg = SeriesDialog(replace(self.cfg), main, self._bottom_files(),
                           self.ed_music.text() or None, existing_analysis=existing)
        dlg.exec()

    # ---------------- прогресс/ошибки/пресеты ----------------

    def _on_segments_changed(self) -> None:
        """Пользователь отредактировал сегменты в таймлайне."""
        if self._plan is not None:
            total = self._plan.total_duration
            n_on = sum(1 for s in self._plan.segments if s.enabled)
            self.statusBar().showMessage(
                f"Сегменты обновлены: включено {n_on}/{len(self._plan.segments)}, "
                f"итого {total:.1f} с")

    def _on_progress(self, frac: float, label: str) -> None:
        self._bar.setValue(int(frac * 100))
        self.statusBar().showMessage(f"{label}: {int(frac * 100)}%")

    def _on_failed(self, msg: str) -> None:
        log.error("Ошибка: %s", msg)
        QMessageBox.critical(self, "Ошибка", msg)

    def _on_cancelled(self) -> None:
        self.statusBar().showMessage("Отменено")
        QMessageBox.information(self, "Отменено", "Рендер отменён.")

    def _on_worker_done(self, what: str) -> None:
        self._worker = None
        self._set_busy(False)
        self._update_actions()
        log.info("%s завершён", what)

    def _on_preset_save(self) -> None:
        self.cfg = self._settings_panel.apply_to(self.cfg)
        path, _ = QFileDialog.getSaveFileName(self, "Сохранить пресет", "preset.json",
                                              "Пресет (*.json)")
        if path:
            save_settings(self.cfg, path)
            self.statusBar().showMessage(f"Пресет сохранён: {path}")

    def _on_preset_load(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Загрузить пресет", "",
                                              "Пресет (*.json)")
        if not path:
            return
        try:
            self.cfg = load_settings(path)
            self._settings_panel.load_from(self.cfg)
            self.statusBar().showMessage(f"Пресет загружен: {path}")
        except Exception as e:  # noqa: BLE001
            QMessageBox.critical(self, "Ошибка", f"Не удалось загрузить пресет:\n{e}")
