"""Пакетная обработка: полный рендер нескольких исходников (Этап 6).

Каждый файл анализируется и экспортируется независимо; ошибка одного
файла не останавливает пакет — она записывается в результат. Отмена
(cancel_event) прекращает работу после текущего ffmpeg-процесса.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

from config.settings import Settings
from core.export import export_video
from utils.run import Cancelled

log = logging.getLogger(__name__)


@dataclass
class BatchItem:
    source: str
    ok: bool
    message: str
    out_path: str | None = None


def process_many(
    files: list[str],
    bottom_video: str,
    music_path: str | None,
    cfg: Settings,
    out_dir: str,
    progress=None,
    cancel_event=None,
) -> list[BatchItem]:
    """Прогнать пайплайн по каждому файлу. Возвращает список результатов."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    items: list[BatchItem] = []
    n = len(files)
    report = progress or (lambda f, l: None)

    for i, src in enumerate(files):
        if cancel_event is not None and cancel_event.is_set():
            break
        base = i / n
        weight = 1.0 / n
        out = out_dir / f"{Path(src).stem}_vertical.mp4"
        tag = f"[{i + 1}/{n}] {Path(src).name}"

        try:
            export_video(
                src, bottom_video, music_path, cfg, out,
                progress=lambda f, l, b=base, w=weight, t=tag: report(b + w * f, f"{t}: {l}"),
                cancel_event=cancel_event,
            )
            items.append(BatchItem(src, True, "OK", str(out)))
            log.info("Батч: %s готов", tag)
        except Cancelled:
            log.info("Батч отменён на %s", tag)
            break
        except Exception as e:  # noqa: BLE001 — ошибка одного файла не валит пакет
            log.exception("Батч: ошибка на %s", tag)
            items.append(BatchItem(src, False, str(e), None))

    return items
