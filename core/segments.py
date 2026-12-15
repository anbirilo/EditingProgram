"""Алгоритм выбора сегментов: что оставить в итоговой нарезке (Этап 2).

Логика:
1. Строим «что сохранить» — интервалы вокруг распознанной речи
   и вокруг участков с движением.
2. Объединяем их и склеиваем близкие (merge_gap).
3. Двигаем границы так, чтобы не резать посреди слова: если граница
   попадает внутрь слова — включаем слово целиком.
4. Выбрасываем слишком короткие (min_segment_len).
5. Если суммарно получилось длиннее target_duration — оставляем самые
   «интересные» (плотность речи + движения), а не просто первые попавшиеся.
"""

from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass, field

from config.settings import Settings

log = logging.getLogger(__name__)


@dataclass
class Segment:
    start: float
    end: float
    enabled: bool = True   # флажок для ручного выключения в GUI (этап 5)
    reason: str = ""       # что послужило причиной: "речь", "движение", "речь+движение"

    @property
    def duration(self) -> float:
        return self.end - self.start


@dataclass
class SegmentPlan:
    """Результат нарезки: список сегментов + контекст для их показа/правки."""

    video: str
    segments: list[Segment] = field(default_factory=list)

    @property
    def total_duration(self) -> float:
        """Длительность только включённых сегментов."""
        return sum(s.end - s.start for s in self.segments if s.enabled)

    def to_json(self, path) -> None:
        data = {
            "version": 1,
            "video": self.video,
            "segments": [asdict(s) for s in self.segments],
        }
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)

    @staticmethod
    def from_json(path) -> "SegmentPlan":
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        segs = [Segment(**s) for s in data.get("segments", [])]
        return SegmentPlan(video=data.get("video", ""), segments=segs)


def _merge_intervals(intervals: list[list[float]], gap: float) -> list[list[float]]:
    """Склеить перекрывающиеся и близкие (зазор < gap) интервалы."""
    if not intervals:
        return []
    intervals = sorted(intervals)
    merged = [list(intervals[0])]
    for a, b in intervals[1:]:
        if a - merged[-1][1] < gap:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    return merged


def _snap_to_words(interval: list[float], words) -> None:
    """Не резать посреди слова: граница, попавшая внутрь слова, отодвигается
    так, чтобы слово вошло целиком."""
    a, b = interval
    for w in words:
        if w.end <= a or w.start >= b:
            continue
        if w.start < a < w.end:      # начало интервала режет слово
            a = w.start
        if w.start < b < w.end:      # конец интервала режет слово
            b = w.end
    interval[0], interval[1] = a, b


def _score(interval: list[float], words, motion) -> float:
    """Оценка «интересности» сегмента: плотность речи + половина плотности движения."""
    length = max(1e-6, interval[1] - interval[0])

    def covered(src: list[tuple[float, float]]) -> float:
        t = sum(max(0.0, min(iv[1], interval[1]) - max(iv[0], interval[0])) for iv in src)
        return min(1.0, t / length)

    speech = covered([(w.start, w.end) for w in words])
    move = covered(motion)
    return speech + 0.5 * move


def select_segments(
    words,
    motion: list[tuple[float, float]],
    video_duration: float,
    cfg: Settings,
) -> list[Segment]:
    """Построить финальный список сегментов. Чистая функция — легко тестировать."""
    if video_duration <= 0:
        return []

    # 1. Интервалы-кандидаты с отступами (речь важнее — падding у неё меньше,
    #    иначе пауза 0.6 с между фразами размоет границы).
    keep: list[list[float]] = []
    for w in words:
        keep.append([max(0.0, w.start - cfg.speech_padding),
                     min(video_duration, w.end + cfg.speech_padding)])
    for a, b in motion:
        keep.append([max(0.0, a - cfg.motion_padding),
                     min(video_duration, b + cfg.motion_padding)])
    if not keep:
        log.warning("Ни речи, ни движения не найдено — нарезка пуста.")
        return []

    # 2. Слияние + защита слов на границах.
    merged = _merge_intervals(keep, cfg.merge_gap)
    for iv in merged:
        _snap_to_words(iv, words)
    merged = _merge_intervals(merged, cfg.merge_gap)  # после сдвигов могли соприкоснуться

    # 3. Минимальная длина.
    segments = [
        Segment(start=a, end=b, reason="речь+движение")
        for a, b in merged
        if b - a >= cfg.min_segment_len
    ]

    # 4. Целевая длительность: если перебор — оставляем самые интересные.
    total = sum(s.duration for s in segments)
    if total > cfg.target_duration > 0:
        ranked = sorted(
            range(len(segments)),
            key=lambda i: (-_score([segments[i].start, segments[i].end], words, motion), i),
        )
        kept_idx, acc = set(), 0.0
        for i in ranked:
            if acc >= cfg.target_duration:
                break
            kept_idx.add(i)
            acc += segments[i].duration
        segments = [s for i, s in enumerate(segments) if i in kept_idx]

    segments.sort(key=lambda s: s.start)
    log.info("Выбрано сегментов: %d, суммарно %.1f с (цель %.1f с)",
             len(segments), sum(s.duration for s in segments), cfg.target_duration)
    return segments
