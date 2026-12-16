"""Точка входа: python main.py [--smoke]

--smoke — служебный режим самопроверки (для собранного exe): показать окно,
проверить ffmpeg/модель и выйти с кодом 0/1. Отчёт — в stdout (если есть)
и в файл %TEMP%\\verticalcut_smoke.txt. GUI-логи пишутся как обычно.
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from ui.main_window import MainWindow  # noqa: E402
from utils.logging_setup import install_excepthooks, setup_logging  # noqa: E402


def _run_smoke_checks() -> int:
    """Проверки переносимой сборки: ffmpeg/ffprobe и whisper-модель в комплекте."""
    lines: list[str] = []
    code = 0
    try:
        from core.ffmpeg_check import ensure_ffmpeg, versions

        paths = ensure_ffmpeg()
        for key, ver in versions().items():
            first = ver.splitlines()[0] if ver else "?"
            lines.append(f"SMOKE {key}: {first} -> {paths[key]}")
    except Exception as e:  # noqa: BLE001
        lines.append(f"SMOKE FAIL ffmpeg: {e}")
        code = 1
    try:
        from config.settings import settings
        from core.asr import _bundled_model_dir

        model_dir = _bundled_model_dir(settings.whisper_model)
        lines.append("SMOKE model: "
                     + (f"bundled: {model_dir}" if model_dir
                        else "not bundled (download on first run)"))
    except Exception as e:  # noqa: BLE001
        lines.append(f"SMOKE FAIL model: {e}")
        code = 1

    report = "\n".join(lines)
    try:
        Path(tempfile.gettempdir(), "verticalcut_smoke.txt").write_text(
            report, encoding="utf-8")
    except OSError:
        pass
    try:
        print(report)  # в GUI-сборке stdout может отсутствовать
    except Exception:  # noqa: BLE001
        pass
    return code


def main() -> int:
    smoke = "--smoke" in sys.argv[1:]
    setup_logging(ROOT / "logs")
    install_excepthooks(show_gui=not smoke)  # в смоук-режиме без модальных окон

    app = QApplication(sys.argv)
    window = MainWindow()
    window.resize(1280, 820)
    window.show()

    exit_code = 0
    if smoke:
        exit_code = _run_smoke_checks()
        QTimer.singleShot(0, app.quit)
    app.exec()
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
