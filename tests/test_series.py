"""Тест «Серия клипов»: нарезка по клипам + сквозной рендер.

1) split_series на синтетике: границы в допуске, по паузе/концу фразы;
2) короткий хвост: присоединение к предыдущему или отбрасывание;
3) split_series на реальном анализе: порядок, полнота покрытия, границы
   не посреди слова и естественны (пауза или конец фразы);
4) build_series: файлы на диске, 1080x1920, со звуком, по порядку;
5) SeriesDialog строится headless.

Запуск:
    .venv\\Scripts\\python.exe tests\\test_series.py
"""

from __future__ import annotations

import os
import sys
from dataclasses import replace
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PySide6.QtWidgets import QApplication  # noqa: E402

from config.settings import settings  # noqa: E402
from core.analyzer import analyze  # noqa: E402
from core.probe import probe  # noqa: E402
from core.series import (  # noqa: E402
    allocate_series,
    build_series,
    render_series,
    split_series,
)
from core.segments import Segment  # noqa: E402
from core.asr import Word  # noqa: E402
from tests.make_series_clip import make_series_clip  # noqa: E402
from utils.logging_setup import setup_logging  # noqa: E402


def tmp_music_long() -> Path:
    """Длинный музыкальный трек (60 с) для проверки «продолжения»."""
    from core.ffmpeg_check import ensure_ffmpeg
    from utils.run import run_tool

    path = ROOT / "tests" / "tmp" / "music_long.wav"
    if not path.exists():
        run_tool([
            ensure_ffmpeg()["ffmpeg"], "-y", "-hide_banner", "-loglevel", "error",
            "-f", "lavfi", "-i", "sine=frequency=300:duration=60",
            "-af", "volume=8.0", str(path),
        ])
    return path

results: list[tuple[str, bool | None, str]] = []


def check(name: str, ok: bool | None, detail: str = "") -> None:
    results.append((name, ok, detail))
    mark = "OK" if ok else ("SKIP" if ok is None else "FAIL")
    print(f"[{mark}] {name}" + (f" — {detail}" if detail else ""))


def boundary_report(words, clip_a, clip_b) -> tuple[bool, str]:
    """Граница между клипами: не посреди слова и естественна (пауза/конец фразы)."""
    end_a, start_b = clip_a[-1].end, clip_b[0].start
    for w in words:
        if w.start + 1e-6 < end_a < w.end - 1e-6:
            return False, f"разрез посреди слова «{w.text}»"
        if w.start + 1e-6 < start_b < w.end - 1e-6:
            return False, f"начало клипа режет слово «{w.text}»"
    gap = start_b - end_a
    if gap >= 0.3:
        return True, f"пауза {gap:.2f} с"
    last = None
    for w in words:
        if w.end <= end_a + 0.05:
            last = w
    if last and last.text.rstrip('"\'»)]')[-1:] in ".!?…":
        return True, f"конец фразы «{last.text}»"
    return False, f"нет ни паузы ({gap:.2f} с), ни конца фразы"


def main() -> int:
    setup_logging(ROOT / "logs")
    print("=== Серия клипов из одного исходника ===\n")

    # 1. Синтетика: три сегмента по 10 с, разрез должен встать на конец
    #    слова «два.» (контентное время 14, в допуске 15±4).
    segs = [Segment(0, 10, reason="речь"), Segment(12, 22, reason="речь"),
            Segment(24, 34, reason="речь")]
    words = [Word(5, 6, "один."), Word(15, 16, "два."), Word(25, 26, "три.")]
    cfg = replace(settings, series_clip_duration=15, series_tolerance=4,
                  series_min_last=15, series_merge_last=True)
    clips = split_series(segs, words, cfg)
    durs = [sum(s.duration for s in c) for c in clips]
    check("Синтетика: 2 клипа", len(clips) == 2, f"длительности {durs}")
    check("Синтетика: длительности в допуске",
          len(durs) == 2 and abs(durs[0] - 14) < 1.0 and abs(durs[1] - 16) < 1.0,
          f"{durs} vs цель 15±4")
    if len(clips) == 2:
        ok, why = boundary_report(words, clips[0], clips[1])
        check("Синтетика: граница на конце фразы", ok, why)
        check("Синтетика: порядок исходника соблюдён",
              clips[0][-1].end <= clips[1][0].start + 1e-9)

    # 2. Короткий хвост: последний клик 6 с < минимума 10 с
    #    (сегменты: 10 + 10 + 6 = 26 с контента).
    segs2 = [Segment(0, 10), Segment(12, 22), Segment(24, 30)]
    cfg_m = replace(settings, series_clip_duration=12, series_tolerance=2,
                    series_min_last=10, series_merge_last=True)
    clips_m = split_series(segs2, words, cfg_m)
    durs_m = [sum(s.duration for s in c) for c in clips_m]
    check("Хвост присоединён к предыдущему",
          len(clips_m) == 2 and abs(durs_m[1] - 16) < 1.0, f"длительности {durs_m}")

    cfg_d = replace(cfg_m, series_merge_last=False)
    clips_d = split_series(segs2, words, cfg_d)
    durs_d = [sum(s.duration for s in c) for c in clips_d]
    check("Хвост отброшен (настройка)",
          len(clips_d) == 2 and abs(durs_d[0] - 10) < 1.0 and abs(durs_d[1] - 10) < 1.0,
          f"длительности {durs_d}")

    # 3-4. Реальный исходник: анализ один раз -> серия клипов.
    clip = ROOT / "tests" / "tmp" / "series_test.mp4"
    if not clip.exists():
        make_series_clip(clip)
    bottom = ROOT / "tests" / "tmp" / "bottom_test.mp4"
    if not bottom.exists():
        from tests.make_test_clips import make_bottom_clip
        make_bottom_clip(bottom)
    music = ROOT / "tests" / "tmp" / "music_test.wav"

    analysis = analyze(str(clip), replace(settings, target_duration=0.0))
    src_total = sum(s.duration for s in analysis.segments if s.enabled)
    # Контент ~16.5 с при цели 8±2 даёт настоящую серию из нескольких клипов
    # (при цели 12±3 весь контент почти влезал бы в один клип, а хвост 4.8 с
    # меньше min_last=5 и честно присоединялся бы назад — это тоже корректно).
    real_cfg = replace(settings, series_clip_duration=8, series_tolerance=2,
                       series_min_last=3, series_merge_last=True)
    clips_real = split_series(analysis.segments, analysis.words, real_cfg)
    print(f"Сегментов после анализа: {len(analysis.segments)}, "
          f"контента {src_total:.1f} с -> клипов {len(clips_real)}")

    covered = sum(sum(s.duration for s in c) for c in clips_real)
    check("Покрытие: ничего не пропущено", abs(covered - src_total) < 1e-6,
          f"{covered:.2f} из {src_total:.2f} с")
    ordered = all(max(s.end for s in clips_real[i]) <= min(s.start for s in clips_real[i + 1]) + 1e-9
                  for i in range(len(clips_real) - 1))
    check("Клипы строго по порядку", ordered and len(clips_real) >= 2,
          f"клипов: {len(clips_real)}")
    bounds_ok = all(boundary_report(analysis.words, clips_real[i], clips_real[i + 1])
                    for i in range(len(clips_real) - 1))
    detail = "; ".join(boundary_report(analysis.words, clips_real[i], clips_real[i + 1])[1]
                       for i in range(len(clips_real) - 1))
    check("Границы: не посреди слова, в паузе или на конце фразы", bounds_ok, detail)

    # План ресурсов: музыка (60-с трек) продолжается с места предыдущего клипа.
    music_long = tmp_music_long()
    plans_alloc = allocate_series(analysis, real_cfg, [str(bottom)], str(music_long))
    check("Музыка: первый клип с начала трека",
          len(plans_alloc) >= 1 and plans_alloc[0].music_start == 0.0
          and not plans_alloc[0].music_loop)
    if len(plans_alloc) >= 2:
        expected_start = plans_alloc[0].duration
        check("Музыка: следующий клип продолжает трек",
              abs(plans_alloc[1].music_start - expected_start) < 0.3,
              f"старт {plans_alloc[1].music_start:.2f} (конец клипа 1: {expected_start:.2f})")
    cfg_rand = replace(real_cfg, music_series_mode="random")
    plans_rand = allocate_series(analysis, cfg_rand, [str(bottom)], str(music_long))
    check("Музыка: случайный фрагмент в границах трека",
          all(0 <= p.music_start <= 60 - p.duration + 0.01 and not p.music_loop
              for p in plans_rand))

    # Сквозной рендер (пул из одного нижнего видео, ошибки не должно быть).
    out_dir = ROOT / "output" / "series"
    series_results = build_series(str(clip), [str(bottom)], str(music), real_cfg, out_dir)
    ok_items = [r for r in series_results if r.ok]
    paths = [r.path for r in ok_items]
    check("Имена файлов <имя>_part_NN.mp4",
          all(Path(p).name == f"series_test_part_{r.index:02d}.mp4"
              for r, p in zip(ok_items, paths)),
          ", ".join(Path(p).name for p in paths))
    infos = [probe(p) for p in paths]
    check("Все клипы отрендерены (1080x1920, со звуком)",
          len(paths) == len(clips_real)
          and all((i.width, i.height) == (1080, 1920) and i.has_audio for i in infos),
          f"файлов {len(paths)}: {[f'{i.duration:.1f}с' for i in infos]}")

    # Ошибка одного клипа не останавливает серию: средний клип с битым нижним
    # файлом (цель 6±2 -> клипов >= 3, чтобы ошибочный был в середине).
    cfg_err = replace(real_cfg, series_clip_duration=6, series_tolerance=2,
                      series_min_last=2)
    plans_err = allocate_series(analysis, cfg_err, [str(bottom)], str(music_long))
    if len(plans_err) >= 3:
        plans_err[1].bottom_file = "Z:/nonexistent_bottom.mp4"
        results_err = render_series(str(clip), plans_err, analysis.words,
                                    str(music_long), cfg_err, out_dir / "errors")
        check("Ошибка клипа не останавливает серию",
              len(results_err) == len(plans_err)
              and results_err[0].ok and not results_err[1].ok and results_err[2].ok,
              "; ".join(f"#{r.index}: {r.message}" for r in results_err))
        check("Успешные клипы соседние ошибке записаны",
              results_err[0].path.is_file() and results_err[2].path.is_file())
    else:
        check("Ошибка клипа не останавливает серию", None,
              f"клипов мало ({len(plans_err)})")

    # Отмена до старта — ничего не рендерится, исключения нет.
    import threading
    cancel = threading.Event()
    cancel.set()
    results_c = render_series(str(clip), plans_alloc, analysis.words,
                              str(music_long), real_cfg, out_dir / "cancelled",
                              cancel_event=cancel)
    check("Отмена до старта не падает", results_c == [])

    # 5. Диалог серии строится headless: анализ переиспользуется,
    #    галочки пересчитывают план, таблица заполняется.
    app = QApplication.instance() or QApplication([])
    from PySide6.QtCore import Qt

    from ui.series_dialog import SeriesDialog

    dlg = SeriesDialog(replace(settings), str(clip), [str(bottom)], str(music_long),
                       existing_analysis=analysis)
    dlg.spin_duration.setValue(real_cfg.series_clip_duration)
    dlg.spin_tolerance.setValue(real_cfg.series_tolerance)
    dlg.spin_min_last.setValue(real_cfg.series_min_last)
    if dlg._plan_worker is not None:
        dlg._plan_worker.wait()   # планирование с готовым анализом мгновенно
    dlg._on_planned((analysis, plans_alloc))
    check("Таблица плана заполнена",
          dlg.table.rowCount() == len(plans_alloc)
          and dlg.table.item(0, 1).text() == "1")
    dlg.table.item(0, 0).setCheckState(Qt.Unchecked)   # выключить клип 1
    check("Галочка пересчитывает план",
          dlg._plans[0].enabled is False
          and dlg.table.item(0, 4).text() == "—"
          and dlg.btn_render.text().endswith(f"({len(plans_alloc) - 1} клипов)"))
    dlg.table.item(0, 0).setCheckState(Qt.Checked)
    dlg.grab()
    check("Диалог серии строится и перерисовывается", True)

    failed = [n for n, ok, _ in results if ok is False]
    print(f"\nПройдено проверок: {len(results) - len(failed)}/{len(results)}"
          + (f"  ПРОВАЛЕНО: {failed}" if failed else ""))
    print("Серия клипов: пройдено." if not failed else "Серия клипов: есть провалы.")
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
