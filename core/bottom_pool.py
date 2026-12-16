"""Пул нижних «залипательных» видео для серии клипов.

Выдаёт куски (файл, тайм-код старта) под длительность каждого клипа,
помня позицию (файл + тайм-код) между клипами одной серии. Режимы:
- sequential_loop:  по порядку, список кончился — сначала по кругу;
- sequential_random: по порядку, список кончился — обход в случайном порядке;
- always_random:    каждый клип — случайный кусок любого файла.

Если остаток текущего файла короче нужного — не растягиваем и не зацикливаем
кусок внутри клипа, а переходим к следующему файлу из списка. Если подходящих
кусков нет вовсе (все файлы короче клипа) — аварийный режим: зациклить самый
длинный файл с нуля (старое поведение compose_frame).
"""

from __future__ import annotations

import logging
import random
from dataclasses import dataclass
from pathlib import Path

from core.probe import media_duration

log = logging.getLogger(__name__)

MODE_SEQUENTIAL_LOOP = "sequential_loop"
MODE_SEQUENTIAL_RANDOM = "sequential_random"
MODE_ALWAYS_RANDOM = "always_random"
MODES = (MODE_SEQUENTIAL_LOOP, MODE_SEQUENTIAL_RANDOM, MODE_ALWAYS_RANDOM)

MODE_LABELS = {
    MODE_SEQUENTIAL_LOOP: "По порядку, потом по кругу",
    MODE_SEQUENTIAL_RANDOM: "По порядку, потом в случайном порядке",
    MODE_ALWAYS_RANDOM: "Всегда случайный кусок",
}


@dataclass
class BottomChunk:
    """Кусок нижнего видео под один клип."""

    file: str
    start: float
    loop: bool = False  # аварийный режим: зациклить с этого места


class BottomPool:
    """Позиционированный пул нижних видео (один экземпляр на серию)."""

    def __init__(self, files: list[str], mode: str = MODE_SEQUENTIAL_LOOP,
                 seed: int | None = None):
        self._files = [str(f) for f in files if Path(f).is_file()]
        self._durations = [media_duration(f) for f in self._files]
        self._mode = mode if mode in MODES else MODE_SEQUENTIAL_LOOP
        self._rng = random.Random(seed)
        self._order = list(range(len(self._files)))
        if self._mode == MODE_SEQUENTIAL_RANDOM:
            self._rng.shuffle(self._order)
        self._cursor = 0   # индекс в self._order
        self._pos = 0.0    # тайм-код в текущем файле

    @property
    def files(self) -> list[str]:
        return list(self._files)

    def state(self) -> str:
        """Человекочитаемая позиция (для лога/GUI): файл и тайм-код."""
        if not self._files:
            return "пул пуст"
        f = self._files[self._order[self._cursor]]
        return f"{Path(f).name} @ {self._pos:.1f} с"

    def next_chunk(self, duration: float) -> BottomChunk | None:
        """Выдать кусок на duration секунд. None — в пуле нет файлов."""
        if not self._files:
            return None
        duration = max(0.1, float(duration))
        if self._mode == MODE_ALWAYS_RANDOM:
            return self._random_chunk(duration)
        return self._sequential_chunk(duration)

    # ---------------- режимы ----------------

    def _random_chunk(self, duration: float) -> BottomChunk:
        eligible = [i for i, d in enumerate(self._durations) if d >= duration - 1e-6]
        if eligible:
            i = self._rng.choice(eligible)
            start = self._rng.uniform(0.0, self._durations[i] - duration)
            return BottomChunk(self._files[i], start)
        return self._fallback(duration)

    def _sequential_chunk(self, duration: float) -> BottomChunk | None:
        # До двух проходов по списку: после полного круга позиция сбрасывается,
        # так что файлы, потраченные в первом проходе, снова доступны.
        for _ in range(2 * len(self._files) + 2):
            i = self._order[self._cursor]
            if self._durations[i] - self._pos >= duration - 1e-6:
                chunk = BottomChunk(self._files[i], self._pos)
                self._pos += duration
                return chunk
            self._advance()  # остаток короче нужного — к следующему видео
        return self._fallback(duration)

    def _advance(self) -> None:
        """Перейти к следующему файлу (всегда с его начала)."""
        self._cursor += 1
        self._pos = 0.0
        if self._cursor >= len(self._order):
            self._cursor = 0
            if self._mode == MODE_SEQUENTIAL_RANDOM and len(self._order) > 1:
                self._rng.shuffle(self._order)

    def _fallback(self, duration: float) -> BottomChunk:
        i = max(range(len(self._durations)), key=lambda k: self._durations[k])
        log.warning("Пул нижних видео: нет куска длиной %.1f с — "
                    "зацикливаю самый длинный файл %s с нуля",
                    duration, Path(self._files[i]).name)
        return BottomChunk(self._files[i], 0.0, loop=True)
