"""Точка входа: python main.py [--smoke]

--smoke — служебный режим самопроверки (для собранного exe): показать окно
и сразу выйти с кодом 0. GUI не открывается, лог пишется как обычно.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from ui.main_window import MainWindow  # noqa: E402
from utils.logging_setup import install_excepthooks, setup_logging  # noqa: E402


def main() -> int:
    setup_logging(ROOT / "logs")
    install_excepthooks()

    app = QApplication(sys.argv)
    window = MainWindow()
    window.resize(1280, 820)
    window.show()

    if "--smoke" in sys.argv[1:]:
        # Самопроверка: окно создалось -> сразу выходим успешно.
        QTimer.singleShot(0, app.quit)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
