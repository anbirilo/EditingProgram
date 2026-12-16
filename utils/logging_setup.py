"""Настройка логирования: консоль + ротация файлов logs/app.log (Этап 6).

Ротация (5 МБ x 3 копии) — чтобы долгая работа с батчами не разросла лог
до гигабайтов. install_excepthooks отправляет необработанные исключения
(в т.ч. из потоков) в лог — при сборке в exe с console=False это единственное
место, где видно причину падения.
"""

from __future__ import annotations

import logging
import sys
import threading
from pathlib import Path

from logging.handlers import RotatingFileHandler


def setup_logging(logs_dir: str | Path = "logs", level: int = logging.INFO) -> Path:
    """Инициализировать логгер. Возвращает путь к файлу лога."""
    logs_dir = Path(logs_dir)
    logs_dir.mkdir(parents=True, exist_ok=True)
    log_file = logs_dir / "app.log"

    fmt = "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
    root = logging.getLogger()
    root.setLevel(level)
    root.handlers.clear()
    root.addHandler(logging.StreamHandler(sys.stdout))
    root.addHandler(RotatingFileHandler(
        log_file, maxBytes=5_000_000, backupCount=3, encoding="utf-8"))
    return log_file


def install_excepthooks(show_gui: bool = True) -> None:
    """Необработанные исключения — в лог (и в QMessageBox, если show_gui)."""
    def _report(where: str, tp, val, tb) -> None:
        logging.getLogger("uncaught").critical(
            "Необработанное исключение (%s)", where, exc_info=(tp, val, tb))
        if not show_gui:
            return
        try:
            from PySide6.QtWidgets import QApplication, QMessageBox

            if QApplication.instance() is not None:
                QMessageBox.critical(
                    None, "Непредвиденная ошибка",
                    f"{tp.__name__}: {val}\n\nПодробности — в logs/app.log")
        except Exception:  # noqa: BLE001 — хук не должен падать
            pass

    def sys_hook(tp, val, tb) -> None:
        _report("main thread", tp, val, tb)

    def thread_hook(args: threading.ExceptHookArgs) -> None:
        _report(f"thread {args.thread.name if args.thread else '?'}",
                args.exc_type, args.exc_value, args.exc_traceback)

    sys.excepthook = sys_hook
    threading.excepthook = thread_hook
