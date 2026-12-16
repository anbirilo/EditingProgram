"""Серия клипов из одного длинного исходника.

Существующая логика переиспользуется, не переписывается:
1. Анализ (тишина + движение + речь) выполняется ОДИН раз на весь исходник
   штатным core.analyzer.analyze — только без усечения по target_duration
   (для серии нужны ВСЕ сегменты, а не «лучшие 60 секунд»).
2. split_series — чистая функция: раскладывает накопленные сегменты по
   клипам, ставя границы в паузах или на концах слов/предложений.
3. Каждый клип рендерится штатным core.export.export_video (вырезка ->
   кадр -> субтитры -> музыка), слова пересчитываются им же из общих
   таймингов whisper.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Callable

from config.settings import Settings
from core.analyzer import analyze
from core.asr import Word
from core.bottom_pool import BottomPool
from core.export import export_video
from core.segments import Segment, SegmentPlan

log = logging.getLogger(__name__)

ProgressCB = Callable[[float, str], None]

# Запас при запросе куска нижнего видео: длительность после вырезки может
# отличаться от суммы сегментов на пару кадров, кусок должен её покрывать.
_BOTTOM_MARGIN = 0.5

_SENTENCE_ENDS = ".!?"


@dataclass
class _CutPoint:
    """Возможная точка разреза в «контентном» времени (без вырезанных пауз)."""

    time: float                  # контентное время от начала видео
    pause: float                 # ширина паузы в точке (0 — разрез внутри сегмента)
    seg_idx: int                 # индекс сегмента, к которому относится точка
    inside_offset: float | None  # смещение разреза от начала сегмента (или None)
    sentence: bool               # точка на конце предложения


def _is_sentence_end(text: str) -> bool:
    """Слово заканчивает предложение? (whisper цепляет пунктуацию к слову)."""
    t = text.strip().rstrip('"\'»)]')
    return bool(t) and (t[-1] in _SENTENCE_ENDS or t[-1] == "…")


def _word_ends_inside(seg: Segment, words: list[Word]) -> list[tuple[float, bool]]:
    """Концы слов строго внутри сегмента: [(смещение от начала, конец предложения)]."""
    out = []
    for w in words:
        if w.end <= seg.start + 0.05 or w.start >= seg.end - 0.05:
            continue
        off = w.end - seg.start
        if 0.05 < off < seg.duration - 0.05:
            out.append((off, _is_sentence_end(w.text)))
    return out


def split_series(
    segments: list[Segment],
    words: list[Word],
    cfg: Settings,
) -> list[list[Segment]]:
    """Разложить сегменты по клипам заданной длительности.

    Клипы идут строго по порядку исходника, ничего не пропускается и не
    перемешивается. Граница между клипами ставится по возможности в паузе
    или на конце предложения в допуске от целевой длительности; если пауз
    в допуске нет — по ближайшему концу слова. Сегмент может быть разрезан
    на две части, если граница попадает внутрь него (только по концу слова).

    Возвращает список клипов; клип = список сегментов.
    """
    segs = sorted((s for s in segments if s.enabled), key=lambda s: s.start)
    if not segs:
        return []

    target = max(1.0, float(cfg.series_clip_duration))
    tol = max(0.0, float(cfg.series_tolerance))
    min_last = max(0.0, float(cfg.series_min_last))
    min_clip = max(1.0, cfg.min_segment_len)  # клип короче этого не имеет смысла

    # Контентное время (сумма длительностей сегментов) конца каждого сегмента.
    cum, acc = [], 0.0
    for s in segs:
        acc += s.duration
        cum.append(acc)
    total = acc

    points: list[_CutPoint] = []
    for i, s in enumerate(segs):
        base = cum[i - 1] if i else 0.0
        for off, sent in _word_ends_inside(s, words):
            points.append(_CutPoint(base + off, 0.0, i, off, sent))
        if i + 1 < len(segs):
            # Пауза между сегментами — естественное место разреза.
            points.append(_CutPoint(cum[i], segs[i + 1].start - s.end, i, None, False))
    points.sort(key=lambda p: (p.time, -p.pause))

    def best_for(pos: float) -> _CutPoint | None:
        """Лучший разрез для клипа, начинающегося в контентном времени pos."""
        want = pos + target
        window = [p for p in points
                  if p.time > pos + min_clip and abs(p.time - want) <= tol]
        if window:
            # Приоритет: пауза > конец предложения > конец слова,
            # затем близость к целевой длительности, затем ширина паузы.
            window.sort(key=lambda p: (
                0 if p.pause > 1e-6 else (1 if p.sentence else 2),
                abs(p.time - want),
                -p.pause,
            ))
            return window[0]
        # В допуске ничего нет — ближайший к цели конец слова (гарантирует прогресс).
        beyond = [p for p in points if p.time > pos + min_clip]
        if not beyond:
            return None
        beyond.sort(key=lambda p: (abs(p.time - want), -p.pause))
        return beyond[0]

    def piece(k: int, off_start: float, off_end: float | None) -> Segment:
        s = segs[k]
        return Segment(
            start=s.start + off_start,
            end=s.end if off_end is None else s.start + off_end,
            enabled=True,
            reason=s.reason,
        )

    clips: list[list[Segment]] = []
    pos = 0.0
    start_idx, start_off = 0, 0.0

    while total - pos > target + tol:
        cp = best_for(pos)
        if cp is None:
            break
        clip = [
            piece(k,
                  start_off if k == start_idx else 0.0,
                  cp.inside_offset if (cp.inside_offset is not None and k == cp.seg_idx) else None)
            for k in range(start_idx, cp.seg_idx + 1)
        ]
        clips.append(clip)
        pos = cp.time
        if cp.inside_offset is not None:
            start_idx, start_off = cp.seg_idx, cp.inside_offset
        else:
            start_idx, start_off = cp.seg_idx + 1, 0.0

    # Хвост — последний клип (или материал для присоединения/отбрасывания).
    tail = [piece(k, start_off if k == start_idx else 0.0, None)
            for k in range(start_idx, len(segs))]
    tail_dur = total - pos
    if tail and clips and tail_dur < min_last:
        if cfg.series_merge_last:
            clips[-1].extend(tail)   # короткий хвост присоединяем к предыдущему
        # иначе (series_merge_last=False) — отбрасываем
    elif tail:
        clips.append(tail)

    return [c for c in clips if c]


def build_series(
    source: str,
    bottom_files: list[str],
    music_path: str | None,
    cfg: Settings,
    out_dir: str | Path,
    progress: ProgressCB | None = None,
    cancel_event=None,
) -> list[Path]:
    """Один длинный исходник -> серия готовых клипов в out_dir.

    Анализ делается один раз; каждый клип рендерится общим пайплайном.
    Нижние видео берутся из пула (core.bottom_pool): клип №1 — первый кусок
    первого файла, следующий клип — следующий кусок, и т.д. по режиму
    cfg.bottom_pool_mode; позиция (файл + тайм-код) помнится между клипами.
    Возвращает список путей к клипам (по порядку исходника).
    """
    report = progress or (lambda f, l: None)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    files = [f for f in (bottom_files or []) if Path(f).is_file()]
    if not files:
        raise RuntimeError("Для серии нужно хотя бы одно нижнее видео в списке.")
    pool = BottomPool(files, cfg.bottom_pool_mode)

    # 1. Анализ всего исходника один раз. target_duration=0 отключает
    #    усечение «лучших моментов» — для серии нужны все сегменты подряд.
    #    (analyze не поддерживает отмену — она начнёт действовать с рендера.)
    report(0.0, "Анализ исходника")
    analysis = analyze(
        source, replace(cfg, target_duration=0.0),
        progress=lambda f, l: report(f * 0.10, f"Анализ: {l}"),
    )
    log.info("Анализ: %d сегментов, %d слов", len(analysis.segments), len(analysis.words))

    # 2. Раскладка по клипам.
    clips = split_series(analysis.segments, analysis.words, cfg)
    if not clips:
        raise RuntimeError("Не удалось выделить ни одного клипа: нет речи и движения?")
    total_content = sum(s.end - s.start for c in clips for s in c)
    log.info("Серия: %d клипов, суммарно %.1f с контента", len(clips), total_content)

    # 3. Рендер каждого клипа общим пайплайном. Нижнее видео — кусок из пула:
    #    клип №1 берёт начало первого файла, следующий — продолжение, и т.д.
    #    Запрашиваем длительность клипа + запас на округление кадров при вырезке.
    stem = Path(source).stem
    width = max(2, len(str(len(clips))))
    paths: list[Path] = []
    n = len(clips)
    for i, clip_segs in enumerate(clips):
        if cancel_event is not None and cancel_event.is_set():
            break
        clip_dur = sum(s.end - s.start for s in clip_segs)
        chunk = pool.next_chunk(clip_dur + _BOTTOM_MARGIN)
        log.info("Клип %d: нижний кусок %s @ %.2f с",
                 i + 1, Path(chunk.file).name, chunk.start)
        out = out_dir / f"{stem}_part{i + 1:0{width}d}.mp4"
        plan = SegmentPlan(video=str(source), segments=clip_segs)
        export_video(
            source, chunk.file, music_path, cfg, out,
            plan=plan, words=analysis.words,
            bottom_start=None if chunk.loop else chunk.start,
            bottom_loop=chunk.loop,
            progress=lambda f, l, b=0.10 + 0.90 * i / n, w=0.90 / n, t=i + 1:
                report(b + w * f, f"[{t}/{n}] {Path(out).name}: {l}"),
            cancel_event=cancel_event,
        )
        paths.append(out)
        log.info("Клип %d/%d готов: %s (позиция пула: %s)",
                 i + 1, n, out, pool.state())

    return paths
