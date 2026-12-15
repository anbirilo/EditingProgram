"""Консольный тест Этапа 1.

Проверяет по цепочке:
1) наличие ffmpeg/ffprobe и их версии;
2) чтение метаданных (длительность, fps, разрешение);
3) сборку вертикального кадра 1080x1920 из двух видео (верх/низ),
   с зацикливанием нижнего и звуком только от основного.

Запуск из корня проекта:
    py tests\\test_stage1.py
или
    .venv\\Scripts\\python.exe tests\\test_stage1.py
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.compositor import build_vertical  # noqa: E402
from core.ffmpeg_check import ensure_ffmpeg, versions  # noqa: E402
from core.probe import probe  # noqa: E402
from tests.make_test_clips import (  # noqa: E402
    MAIN_SECONDS,
    make_bottom_clip,
    make_main_clip,
)
from utils.logging_setup import setup_logging  # noqa: E402


def main() -> int:
    log_file = setup_logging(ROOT / "logs")
    print("=== Этап 1: каркас и FFmpeg-обвязка ===")
    print(f"Лог: {log_file}\n")

    # 1. Проверка ffmpeg
    paths = ensure_ffmpeg()
    for key, ver in versions().items():
        print(f"[OK] {key}: {ver}  ({paths[key]})")

    # 2. Тестовые клипы (создаются, только если ещё нет)
    tmp = ROOT / "tests" / "tmp"
    tmp.mkdir(exist_ok=True)
    main_clip = tmp / "main_test.mp4"
    bottom_clip = tmp / "bottom_test.mp4"
    if not main_clip.exists():
        make_main_clip(main_clip)
    if not bottom_clip.exists():
        make_bottom_clip(bottom_clip)

    # 3. Метаданные
    info_main = probe(main_clip)
    info_bottom = probe(bottom_clip)
    print(f"\n[OK] основной: {info_main}")
    print(f"[OK] нижний:   {info_bottom}")

    # 4. Сборка вертикального кадра
    out = ROOT / "output" / "stage1_vertical.mp4"
    print("\nРендер (может занять несколько секунд)...")
    build_vertical(str(main_clip), str(bottom_clip), str(out))
    out_info = probe(out)
    print(f"[OK] результат: {out_info}")

    # 5. Контрольные проверки
    ok_size = (out_info.width, out_info.height) == (1080, 1920)
    ok_duration = abs(out_info.duration - MAIN_SECONDS) < 1.0
    ok_audio = out_info.has_audio
    print(f"\nРазмер 1080x1920:            {'OK' if ok_size else 'FAIL'}")
    print(f"Длительность ~{MAIN_SECONDS} с:          {'OK' if ok_duration else 'FAIL'}")
    print(f"Звук от основного видео:     {'OK' if ok_audio else 'FAIL'}")

    if ok_size and ok_duration and ok_audio:
        print(f"\nЭтап 1 пройден. Открой файл и проверь глазами:\n  {out}")
        return 0
    print("\nЭтап 1: проверки не сошлись — см. лог.")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
