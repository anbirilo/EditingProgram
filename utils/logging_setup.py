"""Настройка логирования: вывод в консоль + файл logs/app.log."""

from __future__ import annotations

import logging
import sys
from pathlib import Path


def setup_logging(logs_dir: str | Path = "logs", level: int = logging.INFO) -> Path:
    """Инициализировать логгер. Возвращает путь к файлу лога."""
    logs_dir = Path(logs_dir)
    logs_dir.mkdir(parents=True, exist_ok=True)
    log_file = logs_dir / "app.log"

    fmt = "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
    logging.basicConfig(
        level=level,
        format=fmt,
        handlers=[
            logging.StreamHandler(sys.stdout),
            logging.FileHandler(log_file, encoding="utf-8"),
        ],
        force=True,  # перезаписать конфиг, если setup вызовут повторно
    )
    return log_file
