"""Серия клипов из одного длинного исходника.

Существующая логика переиспользуется, не переписывается:
1. Анализ (тишина + движение + речь) выполняется ОДИН раз на весь исходник
   штатным core.analyzer.analyze — только без усечения по target_duration
   (для серии нужны ВСЕ сегменты, а не «лучшие 60 секунд»).
2. split_series — чистая функция: раскладывает накопленные сегменты по
   клипам, ставя границы в паузах или на концах слов/предложений.
3. allocate_series — предвыделение ресурсов плана: какое нижнее видео и
   кусок, с какого места музыки (пул и позиции помнятся между клипами).
4. Каждый клип рендерится штатным core.export.export_video (вырезка ->
   кадр -> субтитры -> музыка); слова пересчитываются им же из общих
   таймингов whisper ОТНОСИТЕЛЬНО НАЧАЛА КАЖДОГО КЛИПА.
"""

from __future__ import annotations

import logging
import random
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Callable

from config.settings import Settings
from core.analyzer import AnalysisResult, analyze
from core.asr import Word
from core.bottom_pool import BottomPool
from core.export import export_video
from core.probe import media_duration
from core.segments import Segment, SegmentPlan
from utils.run import Cancelled

log = logging.getLogger(__name__)

ProgressCB = Callable[[float, str], None]

# Запас при запросе куска нижнего видео: длительность после вырезки может
# отличаться от суммы сегментов на пару кадров, кусок должен её покрывать.
_BOTTOM_MARGIN = 0.5

_SENTENCE_ENDS = ".!?"


@dataclass
class SeriesClipPlan:
    """План одного клипа серии (после allocate_series)."""

    index: int                    # номер по порядку исходника, с 1
    segments: list[Segment]
    duration: float               # длительность после вырезки (контент клипа)
    source_start: float           # диапазон в исходнике (для таблицы плана)
    source_end: float
    bottom_file: str = ""         # пусто для отключённых клипов
    bottom_start: float = 0.0
    bottom_loop: bool = False     # аварийное зацикливание нижнего
    music_start: float = 0.0
    music_loop: bool = True       # музыка: False = точный фрагмент без цикла
    enabled: bool = True


@dataclass
class SeriesItemResult:
    """Результат рендера одного клипа (ошибка не останавливает серию)."""

    index: int
    path: Path | None
    ok: bool
    message: str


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


def allocate_series(
    analysis: AnalysisResult,
    cfg: Settings,
    bottom_files: list[str],
    music_path: str | None,
    enabled: list[bool] | None = None,
    seed: int | None = None,
) -> list[SeriesClipPlan]:
    """Раскладка клипов по ресурсам: нижний кусок + старт музыки на каждый клип.

    enabled — маска «рендерить ли клип» (для галочек в таблице плана):
    отключённым клипам ресурсы не выделяются и не расходуются, следующих
    клипов это не сдвигает. seed делает перевыделение (при переключении
    галочек) детерминированным в рамках одного диалога.

    Музыка (cfg.music_series_mode):
    - continue: клип продолжает трек с места, где закончился предыдущий
      РЕНДЕРЕННЫЙ клип; если трек кончается посреди клипа — с начала по кругу;
    - random: каждый клип — случайный фрагмент трека.
    """
    clips = split_series(analysis.segments, analysis.words, cfg)
    if not clips:
        return []

    files = [f for f in (bottom_files or []) if Path(f).is_file()]
    if not files:
        raise RuntimeError("Для серии нужно хотя бы одно нижнее видео в списке.")
    pool = BottomPool(files, cfg.bottom_pool_mode, seed=seed)

    music_len = 0.0
    if music_path and Path(music_path).is_file():
        try:
            music_len = media_duration(music_path)
        except RuntimeError:
            music_len = 0.0
    rng = random.Random(seed)
    music_pos = 0.0

    plans: list[SeriesClipPlan] = []
    for i, clip_segs in enumerate(clips):
        dur = sum(s.end - s.start for s in clip_segs)
        is_on = enabled[i] if enabled and i < len(enabled) else True

        chunk = pool.next_chunk(dur + _BOTTOM_MARGIN) if is_on else None
        bottom_file = chunk.file if chunk else ""
        bottom_start = chunk.start if chunk else 0.0
        bottom_loop = chunk.loop if chunk else False

        music_start, music_loop = 0.0, True
        if music_path and is_on:
            if cfg.music_series_mode == "random" and music_len > 0:
                if music_len >= dur:
                    music_start = rng.uniform(0.0, music_len - dur)
                    music_loop = False
                else:
                    music_start = rng.uniform(0.0, max(0.1, music_len))
                    music_loop = True
            else:  # continue: продолжаем с места предыдущего клипа
                start = music_pos % music_len if music_len > 0 else 0.0
                if music_len > 0 and start + dur <= music_len:
                    music_start, music_loop = start, False
                else:  # трек кончается посреди клипа — с начала по кругу
                    music_start, music_loop = 0.0, True
                music_pos = (music_start + dur) % music_len if music_len > 0 else 0.0

        plans.append(SeriesClipPlan(
            index=i + 1,
            segments=clip_segs,
            duration=dur,
            source_start=clip_segs[0].start,
            source_end=clip_segs[-1].end,
            bottom_file=bottom_file,
            bottom_start=bottom_start,
            bottom_loop=bottom_loop,
            music_start=music_start,
            music_loop=music_loop,
            enabled=is_on,
        ))

    log.info("План серии: %d клипов (%d включено)", len(plans),
             sum(1 for p in plans if p.enabled))
    return plans


def render_series(
    source: str,
    plans: list[SeriesClipPlan],
    words: list[Word],
    music_path: str | None,
    cfg: Settings,
    out_dir: str | Path,
    progress: ProgressCB | None = None,
    cancel_event=None,
) -> list[SeriesItemResult]:
    """Рендер серии по плану. Ошибка одного клипа не останавливает серию.

    Рендерятся только включённые (enabled) клипы, строго по порядку.
    Имена файлов: <имя_исходника>_part_<номер>.mp4 (номер совпадает с
    номером в плане, даже если часть клипов отключена).
    Отмена: завершённые клипы остаются на диске, недоделанный — нет.
    """
    report = progress or (lambda f, l: None)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    enabled = [p for p in plans if p.enabled]
    if not enabled:
        raise RuntimeError("Все клипы отключены — нечего рендерить.")
    n = len(enabled)

    stem = Path(source).stem
    width = max(2, len(str(len(plans))))
    results: list[SeriesItemResult] = []
    done = 0

    for p in plans:
        if not p.enabled:
            results.append(SeriesItemResult(p.index, None, False, "пропущен (отключён)"))
            continue
        if cancel_event is not None and cancel_event.is_set():
            break

        out = out_dir / f"{stem}_part_{p.index:0{width}d}.mp4"
        base, weight = done / n, 1.0 / n
        try:
            export_video(
                source, p.bottom_file, music_path, cfg, out,
                plan=SegmentPlan(video=str(source), segments=p.segments),
                words=words,   # тайминги пересчитаются относительно начала клипа
                bottom_start=None if p.bottom_loop else p.bottom_start,
                bottom_loop=p.bottom_loop,
                music_start=p.music_start,
                music_loop=p.music_loop,
                progress=lambda f, l, b=base, w=weight, t=p.index:
                    report(b + w * f, f"Клип {t} из {n}: {l}"),
                cancel_event=cancel_event,
            )
            results.append(SeriesItemResult(p.index, out, True, "OK"))
            done += 1
        except Cancelled:
            results.append(SeriesItemResult(p.index, None, False, "отменён"))
            break
        except Exception as e:  # noqa: BLE001 — ошибка клипа не валит серию
            log.exception("Клип %d упал", p.index)
            results.append(SeriesItemResult(p.index, None, False, str(e)))

    ok = sum(1 for r in results if r.ok)
    log.info("Серия: готово %d из %d клипов", ok, n)
    return results


def build_series(
    source: str,
    bottom_files: list[str],
    music_path: str | None,
    cfg: Settings,
    out_dir: str | Path,
    progress: ProgressCB | None = None,
    cancel_event=None,
) -> list[SeriesItemResult]:
    """Всё за один вызов: анализ -> план -> рендер (неинтерактивный путь).

    Интерактивный путь (GUI) делает то же самое по шагам:
    analyze -> allocate_series -> render_series.
    """
    report = progress or (lambda f, l: None)
    report(0.0, "Анализ исходника")
    analysis = analyze(
        source, replace(cfg, target_duration=0.0),
        progress=lambda f, l: report(f * 0.10, f"Анализ: {l}"),
    )
    log.info("Анализ: %d сегментов, %d слов", len(analysis.segments), len(analysis.words))

    plan_cfg = cfg
    plans = allocate_series(analysis, plan_cfg, bottom_files, music_path)
    report(0.10, "План готов")
    return render_series(
        source, plans, analysis.words, music_path, cfg, out_dir,
        progress=lambda f, l: report(0.10 + 0.90 * f, l),
        cancel_event=cancel_event,
    )
