"""Пересчёт таймингов после вырезания пауз (Этап 3).

Итоговый ролик — это конкатенация включённых сегментов. Слово из
исходника попадает в итог, если его центр внутри какого-то сегмента,
и сдвигается на длительность всего, что было вырезано до него.
"""

from __future__ import annotations

from core.asr import Word
from core.segments import Segment


def map_words(words: list[Word], segments: list[Segment]) -> list[Word]:
    """Слова исходного таймлайна -> слова таймлайна итогового ролика.

    Сегменты, выключенные вручную (enabled=False), в итог не попадают —
    их слова выпадают вместе с ними.
    """
    enabled = sorted((s for s in segments if s.enabled), key=lambda s: s.start)

    result: list[Word] = []
    offset = 0.0  # сколько секунд вырезано до начала текущего сегмента
    for seg in enabled:
        for w in words:
            center = (w.start + w.end) / 2
            if seg.start <= center <= seg.end:
                # Слово могло чуть вылезать за сегмент (редактирование границ
                # вручную) — обрезаем по сегменту, чтобы не вылезти из ролика.
                start = max(w.start, seg.start) - seg.start + offset
                end = min(w.end, seg.end) - seg.start + offset
                if end > start:
                    result.append(Word(start=start, end=end, text=w.text))
        offset += seg.end - seg.start
    return result


def group_words(words: list[Word], per_group: int = 3, max_gap: float = 0.6) -> list[list[Word]]:
    """Разбить слова на группы по per_group, разрывая на больших паузах."""
    per_group = max(1, per_group)
    groups: list[list[Word]] = []
    current: list[Word] = []
    for w in words:
        if current and (len(current) >= per_group or w.start - current[-1].end > max_gap):
            groups.append(current)
            current = []
        current.append(w)
    if current:
        groups.append(current)
    return groups
