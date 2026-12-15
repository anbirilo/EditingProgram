"""Обёртки над subprocess для ffmpeg/ffprobe.

Почему subprocess, а не ffmpeg-python: ffmpeg-python только строит тот же
граф фильтров и всё равно запускает subprocess под капотом, добавляя свой
слой абстракции. Прямой subprocess даёт полный контроль над stderr,
таймаутами и последующей отменой процесса (нужно для прогресс-бара
и кнопки «Отмена» в GUI на этапе 5).
"""

from __future__ import annotations

import re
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


class Cancelled(Exception):
    """Процесс ffmpeg был отменён пользователем."""


# Строка `-progress pipe:1`: out_time_us / out_time_ms (значение в МИКРОсекундах,
# despite имя _ms), fallback - out_time=H:MM:SS.cc.
_RE_OUT_TIME = re.compile(r"^out_time_us=(\d+)")
_RE_OUT_TIME_MS = re.compile(r"^out_time_ms=(\d+)")


def parse_out_time(line: str) -> float | None:
    """Секунды из строки вывода `-progress pipe:1` (или None)."""
    m = _RE_OUT_TIME.match(line) or _RE_OUT_TIME_MS.match(line)
    if m:
        return int(m.group(1)) / 1_000_000.0
    return None


def run_ffmpeg(
    args: Iterable[str],
    on_line: Callable[[str], None] | None = None,
    cwd: str | Path | None = None,
    cancel_event=None,
) -> tuple[int, list[str]]:
    """Потоковый запуск ffmpeg.

    stderr и stdout объединены: если вызывающий добавил `-progress pipe:1`,
    в поток приходят строки прогресса `key=value` — их парсит
    utils.run.parse_out_time.

    cancel_event (threading.Event): если установлен, процесс терминаруется
    и бросается Cancelled — на этапе 5 кнопку «Отмена» цепляем прямо сюда.

    Возвращает (код возврата, список строк вывода).
    """
    args = [str(a) for a in args]
    proc = subprocess.Popen(
        args,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        cwd=str(cwd) if cwd else None,
    )
    assert proc.stdout is not None

    lines: list[str] = []
    buf = ""
    cancelled = False
    while True:
        ch = proc.stdout.read(1)
        if not ch:
            break
        if ch in "\r\n":
            line = buf.strip()
            buf = ""
            if line:
                lines.append(line)
                if on_line:
                    on_line(line)
            if cancel_event is not None and cancel_event.is_set():
                cancelled = True
                break
        else:
            buf += ch

    if cancelled:
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()
        raise Cancelled("Рендер отменён пользователем")

    if buf.strip():
        lines.append(buf.strip())

    code = proc.wait()
    return code, lines
