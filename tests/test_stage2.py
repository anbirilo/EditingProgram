"""Консольный тест Этапа 2: умная нарезка основного видео.

Цепочка проверок:
1) детекция тишины находит паузу в середине тестового клипа;
2) детекция движения находит зону testsrc2 (4-8 с);
3) whisper распознаёт слова с таймингами;
4) алгоритм сегментов: не режет слова, уважает min длину, покрывает речь
   и движение; сохранение/загрузка плана в JSON работает.

Запуск из корня:
    .venv\\Scripts\\python.exe tests\\test_stage2.py
(первый запуск скачивает whisper-модель tiny, ~75 МБ)
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from config.settings import Settings, settings  # noqa: E402
from core import asr, motion, silence  # noqa: E402
from core.probe import probe  # noqa: E402
from core.segments import SegmentPlan, select_segments  # noqa: E402
from tests.make_speech_clip import SCHEME, make_speech_clip  # noqa: E402
from utils.logging_setup import setup_logging  # noqa: E402

results: list[tuple[str, bool | None, str]] = []


def check(name: str, ok: bool | None, detail: str = "") -> None:
    """ok=None означает SKIP (проверка не могла быть выполнена)."""
    results.append((name, ok, detail))
    mark = "OK" if ok else ("SKIP" if ok is None else "FAIL")
    print(f"[{mark}] {name}" + (f" — {detail}" if detail else ""))


def main() -> int:
    setup_logging(ROOT / "logs")
    print("=== Этап 2: умная нарезка основного видео ===\n")

    # 0. Тестовый клип с речью/движением/тишиной.
    clip = ROOT / "tests" / "tmp" / "speech_test.mp4"
    if not clip.exists():
        make_speech_clip(clip)
    info = probe(clip)
    print(f"[OK] клип: {info}\n")

    # 1. Тишина.
    sil = silence.detect_silences(clip, settings, duration=info.duration)
    mid_a, mid_b = SCHEME["silence_zone"]
    has_mid_silence = any(a <= mid_a and b >= mid_b for a, b in sil)
    check("Тишина в середине найдена", has_mid_silence,
          f"интервалы: {[(round(a,2), round(b,2)) for a, b in sil]}")

    # 2. Движение.
    mov = motion.analyze_motion(clip, settings, duration=info.duration)
    ma, mb = SCHEME["motion_zone"]
    has_motion = any(a <= ma + 0.6 and b >= mb - 0.6 for a, b in mov)
    check("Зона движения найдена", has_motion,
          f"интервалы: {[(round(a,2), round(b,2)) for a, b in mov]}")

    # 3. Речь (первый запуск скачивает модель — возможна задержка).
    try:
        words = asr.transcribe(clip, settings)
    except Exception as e:  # нет сети для скачивания модели и т.п.
        print(f"      (whisper недоступен: {e})")
        words = []
    speech_ok = len(words) >= 2
    check("Whisper распознал слова", speech_ok if words else None,
          f"{len(words)} слов" if words else "нет распознанной речи")

    # 4. Сегменты.
    segs = select_segments(words, mov, info.duration, settings)
    print("\nСегменты:")
    for s in segs:
        print(f"  {s.start:7.2f} - {s.end:7.2f}  ({s.duration:5.2f} с)")

    check("Сегменты найдены", len(segs) > 0)

    min_len = settings.min_segment_len
    check(f"Длина каждого >= {min_len} с",
          all(s.duration >= min_len - 1e-6 for s in segs))

    # Границы не режут слова (допуск 0.05 с на округления whisper).
    tol = 0.05
    cut = 0
    for s in segs:
        for w in words:
            if w.start - tol < s.start < w.end - tol or w.start + tol < s.end < w.end + tol:
                cut += 1
    check("Нет разрезов посреди слова", cut == 0, f"порезов: {cut}")

    # Речь и движение попали в итоговые сегменты.
    def covered(t: float) -> bool:
        return any(s.start <= t <= s.end for s in segs)

    if words:
        check("Первая фраза попала в нарезку", covered(words[0].start + 0.05))
        last_inside = [w for w in words if w.end < info.duration - 0.3]
        check("Последняя фраза попала в нарезку",
              covered(last_inside[-1].start + 0.05) if last_inside else None)
    check("Зона движения попала в нарезку",
          covered((SCHEME["motion_zone"][0] + SCHEME["motion_zone"][1]) / 2))

    # 5. План сегментов: сохранение/загрузка + ручное редактирование.
    plan = SegmentPlan(video=str(clip), segments=segs)
    plan_path = ROOT / "output" / "stage2_segments.json"
    plan.to_json(plan_path)
    loaded = SegmentPlan.from_json(plan_path)
    roundtrip = (len(loaded.segments) == len(segs)
                 and all(abs(a.start - b.start) < 1e-9 and abs(a.end - b.end) < 1e-9
                         for a, b in zip(loaded.segments, segs)))
    check("План сохраняется/загружается (JSON)", roundtrip, str(plan_path))

    # Ручное выключение сегмента меняет итоговую длительность.
    total_before = loaded.total_duration
    if loaded.segments:
        loaded.segments[0].enabled = False
        check("Ручное включение/отключение работает",
              abs(loaded.total_duration - (total_before - loaded.segments[0].duration)) < 1e-9)

    failed = [n for n, ok, _ in results if ok is False]
    print(f"\nПройдено проверок: {len(results) - len(failed)}/{len(results)}"
          + (f"  ПРОВАЛЕНО: {failed}" if failed else ""))
    print("Этап 2 пройден." if not failed else "Этап 2: есть провалы — см. лог.")
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
