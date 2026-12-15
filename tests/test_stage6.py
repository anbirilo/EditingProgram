"""Консольный тест Этапа 6: кодировщики, общий пайплайн, батч, логирование.

Проверки:
1) детекция кодировщиков работает, video_args валидны;
2) export_video (общий пайплайн из core/export) собирает ролик 1080x1920;
3) пакетная обработка двух файлов — оба результата на месте, ошибка
   одного файла не мешает другому (проверяется на файле без речи);
4) отмена батча до старта не падает;
5) лог-файл пишется и растёт.
Сборка exe проверяется отдельно (см. README), здесь — только если exe уже собран.

Запуск:
    .venv\\Scripts\\python.exe tests\\test_stage6.py
"""

from __future__ import annotations

import sys
import threading
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from config.settings import Settings  # noqa: E402
from core import encoder  # noqa: E402
from core.analyzer import analyze  # noqa: E402
from core.batch import process_many  # noqa: E402
from core.export import export_video  # noqa: E402
from core.probe import probe  # noqa: E402
from tests.make_speech_clip import make_speech_clip  # noqa: E402
from utils.logging_setup import setup_logging  # noqa: E402

results: list[tuple[str, bool | None, str]] = []


def check(name: str, ok: bool | None, detail: str = "") -> None:
    results.append((name, ok, detail))
    mark = "OK" if ok else ("SKIP" if ok is None else "FAIL")
    print(f"[{mark}] {name}" + (f" — {detail}" if detail else ""))


def main() -> int:
    log_file = setup_logging(ROOT / "logs")
    print("=== Этап 6: полировка ===\n")

    # Материалы.
    clip = ROOT / "tests" / "tmp" / "speech_test.mp4"
    if not clip.exists():
        make_speech_clip(clip)
    clip2 = ROOT / "tests" / "tmp" / "main_test.mp4"  # без речи (движение+синус)
    if not clip2.exists():
        from tests.make_test_clips import make_main_clip
        make_main_clip(clip2)
    bottom = ROOT / "tests" / "tmp" / "bottom_test.mp4"
    music = ROOT / "tests" / "tmp" / "music_test.wav"

    # 1. Кодировщики.
    encs = encoder.detect_encoders()
    picked = encoder.pick_encoder(Settings())
    args = encoder.video_args(Settings())
    check("Детекция кодировщиков выполняется",
          set(encs.keys()) >= {"h264_nvenc", "h264_qsv"},
          f"nvenc={encs.get('h264_nvenc')}, qsv={encs.get('h264_qsv')}")
    check("Выбран валидный кодировщик",
          picked in ("h264_nvenc", "h264_qsv", "libx264"), picked)
    check("Аргументы кодирования корректны",
          args[0] == "-c:v" and "-pix_fmt" in args, " ".join(args[:6]))

    # 2. Общий пайплайн export_video.
    analysis = analyze(str(clip), Settings())
    out1 = ROOT / "output" / "stage6_single.mp4"
    export_video(str(clip), str(bottom), str(music), Settings(), out1,
                 plan=analysis.to_plan(), words=analysis.words)
    info = probe(out1)
    check("export_video собрал ролик",
          (info.width, info.height) == (1080, 1920) and info.has_audio, str(info))

    # 3. Батч: файл с речью + файл БЕЗ речи (вдруг упадёт — второй должен дожить).
    out_dir = ROOT / "output" / "stage6_batch"
    items = process_many([str(clip), str(clip2)], str(bottom), str(music),
                         Settings(), str(out_dir))
    ok_items = [it for it in items if it.ok]
    check("Батч обработал оба файла", len(ok_items) == 2,
          "; ".join(f"{Path(it.source).name}: {'OK' if it.ok else it.message}"
                    for it in items))
    both_exist = all(Path(it.out_path).is_file() for it in ok_items)
    check("Файлы результата на месте", both_exist,
          ", ".join(Path(it.out_path).name for it in ok_items))

    # 4. Отмена батча до старта — ничего не делает и не падает.
    cancel = threading.Event()
    cancel.set()
    items_c = process_many([str(clip)], str(bottom), str(music),
                           Settings(), str(out_dir / "cancelled"), cancel_event=cancel)
    check("Отмена батча не падает", items_c == [])

    # 5. Логирование.
    grew = log_file.is_file() and log_file.stat().st_size > 1000
    check("Лог-файл пишется", grew, f"{log_file}, {log_file.stat().st_size} байт")

    # 6. Собранный exe (если уже собран PyInstaller'ом) — самопроверка --smoke.
    exe = ROOT / "dist" / "VerticalCut" / "VerticalCut.exe"
    if exe.is_file():
        import subprocess

        cp = subprocess.run([str(exe), "--smoke"], timeout=120,
                            capture_output=True, cwd=str(ROOT))
        check("Собранный exe запускается (--smoke)", cp.returncode == 0,
              f"код {cp.returncode}")
    else:
        check("Собранный exe запускается", None, "exe ещё не собран — см. README")

    failed = [n for n, ok, _ in results if ok is False]
    print(f"\nПройдено проверок: {len(results) - len(failed)}/{len(results)}"
          + (f"  ПРОВАЛЕНО: {failed}" if failed else ""))
    print("Этап 6 пройден." if not failed else "Этап 6: есть провалы.")
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
