"""Обёртки над subprocess для ffmpeg/ffprobe.

Почему subprocess, а не ffmpeg-python: ffmpeg-python только строит тот же
граф фильтров и всё равно запускает subprocess под капотом, добавляя свой
слой абстракции. Прямой subprocess даёт полный контроль над stderr,
таймаутами и последующей отменой процесса (нужно для прогресс-бара
и кнопки «Отмена» в GUI на этапе 5).
"""

from __future__ import annotations

import subprocess
from collections.abc import Callable, Iterable


def run_tool(
    args: Iterable[str],
    timeout: float | None = None,
) -> subprocess.CompletedProcess[str]:
    """Запустить утилиту и вернуть результат с захваченным выводом.

    Подходит для коротких вызовов (ffprobe, ffmpeg -version).
    """
    args = [str(a) for a in args]
    return subprocess.run(
        args,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )


def run_ffmpeg(
    args: Iterable[str],
    on_line: Callable[[str], None] | None = None,
    cwd: str | Path | None = None,
) -> tuple[int, list[str]]:
    """Потоковый запуск ffmpeg.

    Читает stderr по строкам (ffmpeg пишет туда и логи, и прогресс со
    статусами, разделёнными \\r). Каждая строка отдаётся в on_line —
    на этапе 5 туда привяжется прогресс-бар.

    cwd нужен, например, чтобы путь к ass-файлу в фильтре был относительным
    (без мучительного экранирования Windows-путей).

    Возвращает (код возврата, список строк вывода).
    """
    args = [str(a) for a in args]
    proc = subprocess.Popen(
        args,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        cwd=str(cwd) if cwd else None,
    )
    assert proc.stderr is not None

    lines: list[str] = []
    buf = ""
    while True:
        ch = proc.stderr.read(1)
        if not ch:
            break
        if ch in "\r\n":
            line = buf.strip()
            buf = ""
            if line:
                lines.append(line)
                if on_line:
                    on_line(line)
        else:
            buf += ch

    if buf.strip():
        lines.append(buf.strip())

    code = proc.wait()
    return code, lines
