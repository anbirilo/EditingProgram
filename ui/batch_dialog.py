"""Диалог пакетной обработки (Этап 6): несколько исходников -> папка результатов.

Настройки, нижнее видео и музыка берутся из главного окна — диалог
только собирает список исходников и запускает BatchWorker.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QBoxLayout,
    QDialog,
    QFileDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
)

from config.settings import Settings
from ui.workers import BatchWorker

_FILE_FILTER = "Видео (*.mp4 *.mov *.avi *.mkv *.webm)"


class BatchDialog(QDialog):
    def __init__(self, cfg: Settings, bottom_video: str, music_path: str | None,
                 parent=None):
        super().__init__(parent)
        self.setWindowTitle("Пакетная обработка")
        self.resize(640, 520)
        self._cfg = cfg
        self._bottom = bottom_video
        self._music = music_path
        self._worker = None

        lay = QVBoxLayout(self)

        top = QBoxLayout(QBoxLayout.LeftToRight)
        self.list_files = QListWidget()
        self.list_files.setSelectionMode(QListWidget.ExtendedSelection)
        top.addWidget(QLabel("Исходники:"))
        btn_add = QPushButton("Добавить файлы…")
        btn_add.clicked.connect(self._add_files)
        btn_remove = QPushButton("Убрать выбранное")
        btn_remove.clicked.connect(self._remove_selected)
        top_row = QBoxLayout(QBoxLayout.LeftToRight)
        top_row.addWidget(btn_add)
        top_row.addWidget(btn_remove)

        lay.addLayout(top_row)
        lay.addWidget(self.list_files)

        dir_row = QBoxLayout(QBoxLayout.LeftToRight)
        dir_row.addWidget(QLabel("Папка результата:"))
        self.ed_out = QLineEdit(str(Path.home() / "Videos" / "VerticalCut"))
        btn_dir = QPushButton("Обзор…")
        btn_dir.clicked.connect(self._pick_dir)
        dir_row.addWidget(self.ed_out, stretch=1)
        dir_row.addWidget(btn_dir)
        lay.addLayout(dir_row)

        self.bar = QProgressBar()
        self.bar.hide()
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setPlaceholderText("Журнал пакетной обработки…")

        self.btn_run = QPushButton("Обработать всё")
        self.btn_run.clicked.connect(self._run)
        lay.addWidget(self.bar)
        lay.addWidget(self.log_view, stretch=1)
        lay.addWidget(self.btn_run)

        hint = QLabel("Настройки, нижнее видео и музыка берутся из главного окна.")
        hint.setStyleSheet("color:#888;")
        lay.addWidget(hint)

    # ---------------- выбор файлов ----------------

    def _add_files(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(self, "Выберите исходники", "", _FILE_FILTER)
        self.list_files.addItems(files)

    def _remove_selected(self) -> None:
        for item in self.list_files.selectedItems():
            self.list_files.takeItem(self.list_files.row(item))

    def _pick_dir(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Папка результата")
        if d:
            self.ed_out.setText(d)

    # ---------------- запуск ----------------

    def _run(self) -> None:
        files = [self.list_files.item(i).text()
                 for i in range(self.list_files.count())]
        if not files:
            self._log("Добавьте хотя бы один файл.")
            return
        out_dir = self.ed_out.text().strip()
        if not out_dir:
            self._log("Укажите папку результата.")
            return

        self.btn_run.setEnabled(False)
        self.bar.show()
        self._worker = BatchWorker(files, self._bottom, self._music,
                                   self._cfg, out_dir)
        self._worker.progress.connect(self._on_progress)
        self._worker.finished_ok.connect(self._on_done)
        self._worker.failed.connect(self._on_failed)
        self._worker.cancelled.connect(self._on_cancelled)
        self._worker.finished.connect(self._cleanup)
        self._worker.start()

    def reject(self) -> None:  # Esc/крестик во время работы = отмена батча
        if self._worker is not None and self._worker.isRunning():
            self._worker.cancel()
        super().reject()

    # ---------------- колбэки ----------------

    def _on_progress(self, frac: float, label: str) -> None:
        self.bar.setValue(int(frac * 100))
        self._log(label)

    def _on_done(self, items) -> None:
        ok = sum(1 for it in items if it.ok)
        self._log(f"Готово: {ok}/{len(items)} файлов обработано.")
        for it in items:
            status = "OK" if it.ok else f"ОШИБКА: {it.message}"
            self._log(f"  {Path(it.source).name}: {status}"
                      + (f" -> {it.out_path}" if it.ok else ""))

    def _on_failed(self, msg: str) -> None:
        self._log(f"Ошибка: {msg}")

    def _on_cancelled(self) -> None:
        self._log("Отменено.")

    def _cleanup(self) -> None:
        self._worker = None
        self.btn_run.setEnabled(True)

    def _log(self, text: str) -> None:
        self.log_view.appendPlainText(text)
