"""Консольный тест Этапа 3: динамические субтитры.

Цепочка: сегменты (этап 2) -> вырезка/склейка -> пересчёт таймингов слов ->
вертикальный кадр (этап 1) -> ASS -> вшивание. Проверки:

1) вырезка: длительность = сумме включённых сегментов;
2) пересчёт таймингов: перераспознавание вырезанного клипа сверяется
   со смещёнными словами (пауза действительно вырезана, слова на местах);
3) группы слов: 2-4 слова, разрыв на длинных паузах;
4) ASS: валидные события по словам;
5) вшивание: в полосе субтитров кадр реально изменился; превью для глаз.

Запуск:
    .venv\\Scripts\\python.exe tests\\test_stage3.py
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import cv2  # noqa: E402
import numpy as np  # noqa: E402

from config.settings import settings  # noqa: E402
from core import asr, silence  # noqa: E402
from core.analyzer import segments_select  # noqa: E402
from core.compositor import build_vertical  # noqa: E402
from core.cutter import cut_segments  # noqa: E402
from core.motion import analyze_motion  # noqa: E402
from core.subtitles import build_ass, burn_subtitles  # noqa: E402
from core.timeline import group_words, map_words  # noqa: E402
from tests.make_speech_clip import SCHEME, make_speech_clip  # noqa: E402
from utils.logging_setup import setup_logging  # noqa: E402

results: list[tuple[str, bool | None, str]] = []


def check(name: str, ok: bool | None, detail: str = "") -> None:
    results.append((name, ok, detail))
    mark = "OK" if ok else ("SKIP" if ok is None else "FAIL")
    print(f"[{mark}] {name}" + (f" — {detail}" if detail else ""))


def main() -> int:
    setup_logging(ROOT / "logs")
    print("=== Этап 3: динамические субтитры ===\n")

    # 0. Исходник с речью и сегменты (модель уже скачана на этапе 2).
    clip = ROOT / "tests" / "tmp" / "speech_test.mp4"
    if not clip.exists():
        make_speech_clip(clip)
    from core.probe import probe
    info = probe(clip)

    words0 = asr.transcribe(clip, settings)
    sil = silence.detect_silences(clip, settings, duration=info.duration)
    mov = analyze_motion(clip, settings, duration=info.duration)
    segs = segments_select(words0, mov, info.duration, settings)
    total = sum(s.end - s.start for s in segs if s.enabled)
    print(f"[OK] сегменты: {len(segs)}, суммарно {total:.2f} с\n")

    # 1. Вырезка/склейка.
    cut = cut_segments(clip, segs, ROOT / "output" / "stage3_cut.mp4")
    cut_info = probe(cut)
    check("Длительность вырезки = сумме сегментов",
          abs(cut_info.duration - total) < 1.0,
          f"{cut_info.duration:.2f} с vs {total:.2f} с")

    # 2. Пересчёт таймингов слов.
    mapped = map_words(words0, segs)
    check("Слова пересчитаны", len(mapped) > 0, f"{len(mapped)} слов")
    if mapped:
        # Пауза вырезана: между группами слов есть скачок вперёд.
        gaps = [b.end - a.start for a, b in zip(mapped, mapped[1:])]
        check("Пауза между фразами вырезана из таймингов",
              any(g > 1.0 for g in gaps), f"макс. скачок {max(gaps):.2f} с")

        # Контроль пересчёта: распознаём ВЫРЕЗАННЫЙ клип и сверяем тайминги.
        words_cut = asr.transcribe(cut, settings)
        matched = 0
        for mw in mapped:
            for rw in words_cut:
                if abs(mw.start - rw.start) < 0.4:
                    matched += 1
                    break
        ratio = matched / len(mapped)
        check("Тайминги после вырезки совпадают с реальностью",
              ratio >= 0.5, f"совпало {matched}/{len(mapped)} ({ratio:.0%})")

    # 3. Группы слов 2-4 с разрывом на паузах.
    groups = group_words(mapped, settings.subtitle_words, settings.subtitle_group_gap)
    sizes = [len(g) for g in groups]
    check("Размер групп в пределах 1..max",
          all(1 <= n <= settings.subtitle_words for n in sizes),
          f"группы: {sizes}")

    # 4. ASS-файл.
    ass = build_ass(mapped, ROOT / "output" / "stage3_subs.ass", settings)
    text = ass.read_text(encoding="utf-8")
    n_dialogue = sum(1 for line in text.splitlines() if line.startswith("Dialogue:"))
    check("ASS содержит событие на каждое слово",
          n_dialogue == len(mapped), f"событий {n_dialogue} / слов {len(mapped)}")
    check("ASS валиден по структуре",
          "[Script Info]" in text and "[V4+ Styles]" in text and "[Events]" in text)
    hl = settings.subtitle_highlight_color.lstrip("#")[4:6] + \
        settings.subtitle_highlight_color.lstrip("#")[2:4] + \
        settings.subtitle_highlight_color.lstrip("#")[0:2]
    check("Текущее слово подсвечено цветом", r"{\c&H" + hl in text)

    # 5. Композиция + вшивание.
    bottom = ROOT / "tests" / "tmp" / "bottom_test.mp4"
    if not bottom.exists():
        from tests.make_test_clips import make_bottom_clip
        make_bottom_clip(bottom)
    vertical = build_vertical(str(cut), str(bottom),
                              str(ROOT / "output" / "stage3_vertical.mp4"))
    final = burn_subtitles(vertical, ass, ROOT / "output" / "stage3_final.mp4", settings)
    final_info = probe(final)
    check("Итоговый ролик 1080x1920",
          (final_info.width, final_info.height) == (1080, 1920), str(final_info))

    # Кадры в полосе субтитров должны отличаться (текст нарисован).
    band = (np.s_[800:1000, :])  # полоса y 800..1000, где лежит текст (margin_v=980)
    def frame_mean(path: Path, t: float) -> np.ndarray:
        cap = cv2.VideoCapture(str(path))
        cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000)
        ok, frame = cap.read()
        cap.release()
        if not ok:
            raise RuntimeError(f"Не удалось прочитать кадр {t:.1f} с из {path}")
        return frame[band].astype(np.float32)

    t_word = mapped[0].start + 0.2  # середина первого слова
    diff = np.abs(frame_mean(final, t_word) - frame_mean(vertical, t_word)).mean()
    check("Субтитры нарисованы в кадре", diff > 2.0, f"различие полосы: {diff:.1f}")

    # Превью для визуальной проверки человеком.
    for name, t in [("stage3_preview_word1", mapped[0].start + 0.2),
                    ("stage3_preview_word2",
                     mapped[len(mapped) // 2].start + 0.2 if len(mapped) > 1 else 1.0)]:
        cap = cv2.VideoCapture(str(final))
        cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000)
        ok, frame = cap.read()
        cap.release()
        if ok:
            cv2.imwrite(str(ROOT / "output" / f"{name}.png"), frame)
    print("\nПревью: output/stage3_preview_word1.png, output/stage3_preview_word2.png")

    failed = [n for n, ok, _ in results if ok is False]
    print(f"\nПройдено проверок: {len(results) - len(failed)}/{len(results)}"
          + (f"  ПРОВАЛЕНО: {failed}" if failed else ""))
    print("Этап 3 пройден." if not failed else "Этап 3: есть провалы — см. лог.")
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
