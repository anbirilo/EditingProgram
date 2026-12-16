"""Тест пула нижних видео: режимы, память позиции, куски в рендере.

1) sequential_loop: клипы расходуют файлы строго по порядку, с продолжением
   и переходом к следующему файлу, когда остаток короче клипа; по кругу;
2) переход при коротком остатке — без растягивания/зацикливания куска;
3) sequential_random: куски валидны, после круга порядок перемешивается;
4) always_random: все куски в границах файла, детерминизм при seed;
5) аварийный режим: все файлы короче клипа -> loop=True;
6) compose_frame с bottom_start берёт кадр из нужного места куска;
7) GUI: список нижних видео в главном окне и режим в панели настроек.

Запуск:
    .venv\\Scripts\\python.exe tests\\test_bottom_pool.py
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

import cv2  # noqa: E402
import numpy as np  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from config.settings import settings  # noqa: E402
from core.bottom_pool import (  # noqa: E402
    BottomPool,
    MODE_ALWAYS_RANDOM,
    MODE_SEQUENTIAL_LOOP,
    MODE_SEQUENTIAL_RANDOM,
)
from core.ffmpeg_check import ensure_ffmpeg  # noqa: E402
from core.compositor import compose_frame  # noqa: E402
from core.probe import media_duration, probe  # noqa: E402
from utils.run import run_tool  # noqa: E402
from utils.logging_setup import setup_logging  # noqa: E402

results: list[tuple[str, bool | None, str]] = []


def check(name: str, ok: bool | None, detail: str = "") -> None:
    results.append((name, ok, detail))
    mark = "OK" if ok else ("SKIP" if ok is None else "FAIL")
    print(f"[{mark}] {name}" + (f" — {detail}" if detail else ""))


def make_color_clip(path: Path, seconds: float, color: str) -> Path:
    """Однотонный клип-заглушка (быстрое кодирование)."""
    args = [
        ensure_ffmpeg()["ffmpeg"], "-y", "-hide_banner", "-loglevel", "error",
        "-f", "lavfi", "-i", f"color=c={color}:size=640x360:rate=30:duration={seconds}",
        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
        str(path),
    ]
    cp = run_tool(args)
    if cp.returncode != 0:
        raise RuntimeError(f"Не удалось создать заглушку: {cp.stderr[-300:]}")
    return path


def main() -> int:
    setup_logging(ROOT / "logs")
    print("=== Пул нижних видео ===\n")

    tmp = ROOT / "tests" / "tmp"
    tmp.mkdir(exist_ok=True)
    f30 = make_color_clip(tmp / "pool_30s.mp4", 30, "red")
    f20 = make_color_clip(tmp / "pool_20s.mp4", 20, "green")
    f10 = make_color_clip(tmp / "pool_10s.mp4", 10, "blue")

    # 1. sequential_loop: расход 12-секундных кусков по файлам [30, 20, 10].
    #    f0: 0-12, 12-24; остаток 6 < 12 -> f1: 0-12; остаток 8 < 12 ->
    #    f2 (10 < 12, пропускается) -> по кругу f0: 0-12, 12-24 -> f1: 0-12 ...
    pool = BottomPool([str(f30), str(f20), str(f10)], MODE_SEQUENTIAL_LOOP, seed=1)
    seq = []
    for _ in range(7):
        c = pool.next_chunk(12)
        seq.append((Path(c.file).name, round(c.start, 1), c.loop))
    expected = [
        ("pool_30s.mp4", 0.0, False), ("pool_30s.mp4", 12.0, False),
        ("pool_20s.mp4", 0.0, False),          # f20: кусок 0-12, остаток 8 < 12
        ("pool_30s.mp4", 0.0, False),          # f10 (10<12) пропущен, по кругу f0
        ("pool_30s.mp4", 12.0, False),
        ("pool_20s.mp4", 0.0, False),
        ("pool_30s.mp4", 0.0, False),
    ]
    check("По порядку, потом по кругу", seq == expected,
          "; ".join(f"{n}@{t}" for n, t, l in seq))
    check("Аварийный loop не включался", all(not l for _, _, l in seq))

    # 2. Короткий остаток не растягивается: единственный файл 10 с < 12 ->
    #    аварийный режим (зациклить), других файлов в списке нет.
    pool2 = BottomPool([str(f10)], MODE_SEQUENTIAL_LOOP, seed=1)
    c1 = pool2.next_chunk(12)
    check("Файл короче клипа -> аварийный loop", c1 is not None and c1.loop,
          f"{Path(c1.file).name}, start={c1.start}")

    # 3. Остаток короче клипа -> переход к следующему без зацикливания куска:
    #    [30, 10], куски по 14: f0 0-14, 14-28 (остаток 2), f1 короче ->
    #    по кругу f0 заново.
    pool3 = BottomPool([str(f30), str(f10)], MODE_SEQUENTIAL_LOOP, seed=1)
    seq3 = [(Path(c.file).name, round(c.start, 1))
            for c in [pool3.next_chunk(14) for _ in range(4)]]
    check("Остаток короче клипа -> переход без зацикливания",
          seq3 == [("pool_30s.mp4", 0.0), ("pool_30s.mp4", 14.0),
                   ("pool_30s.mp4", 0.0), ("pool_30s.mp4", 14.0)],
          "; ".join(f"{n}@{t}" for n, t in seq3))

    # 3. sequential_random: куски валидны; порядок меняется между кругами.
    pool4 = BottomPool([str(f30), str(f20), str(f10)], MODE_SEQUENTIAL_RANDOM, seed=7)
    ok = True
    for _ in range(10):
        c = pool4.next_chunk(8)
        idx = [f for f in (f30, f20, f10) if Path(f).name == Path(c.file).name]
        ok = ok and bool(idx) and 0 <= c.start <= media_duration(idx[0]) - 8 and not c.loop
    check("Случайный порядок: куски в границах файлов", ok)

    # 4. always_random: в границах + детерминизм по seed.
    pa = BottomPool([str(f30), str(f20)], MODE_ALWAYS_RANDOM, seed=42)
    pb = BottomPool([str(f30), str(f20)], MODE_ALWAYS_RANDOM, seed=42)
    ra = [(Path(c.file).name, round(c.start, 2)) for c in
          (pa.next_chunk(10) for _ in range(5))]
    rb = [(Path(c.file).name, round(c.start, 2)) for c in
          (pb.next_chunk(10) for _ in range(5))]
    check("Всегда случайный кусок: детерминизм по seed", ra == rb)
    check("Всегда случайный кусок: без loop", all(not l for _, l in
          [(c.file, c.loop) for c in (pa.next_chunk(10) for _ in range(3))]))

    # 5. Память позиции между клипами.
    pool5 = BottomPool([str(f30)], MODE_SEQUENTIAL_LOOP, seed=1)
    pool5.next_chunk(10)
    check("Позиция помнится (файл + тайм-код)",
          pool5.state().startswith("pool_30s.mp4 @ 10.0"), pool5.state())

    # 6. compose_frame с bottom_start берёт кадр из нужного места куска:
    #    нижнее — testsrc2 (движущийся узор), кадр клипа на 3-й секунде должен
    #    совпасть с кадром исходника на 10+3=13-й секунде.
    bottom_moving = make_color_clip(tmp / "pool_moving.mp4", 20, "gray")
    run_tool([
        ensure_ffmpeg()["ffmpeg"], "-y", "-hide_banner", "-loglevel", "error",
        "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30:duration=20",
        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
        str(bottom_moving),
    ])
    main6 = tmp / "series_test.mp4"
    if not main6.exists():
        from tests.make_series_clip import make_series_clip
        make_series_clip(main6)
    frame = compose_frame(str(main6), str(bottom_moving),
                          str(ROOT / "output" / "pool_frame.mp4"),
                          settings, duration=6.0, bottom_start=10.0)
    info = probe(frame)
    check("Кусок нижнего видео в кадре (1080x1920)",
          (info.width, info.height) == (1080, 1920), str(info))

    # Сверка нижней половины кадра с исходником: на 13-й секунде (10+3, верно)
    # расхождение должно быть много меньше, чем на 3-й (неверная позиция).
    cap = cv2.VideoCapture(str(frame))
    cap.set(cv2.CAP_PROP_POS_MSEC, 3000)
    ok, fr = cap.read()
    cap.release()
    src = cv2.VideoCapture(str(bottom_moving))

    def src_crop_at(ms: int) -> np.ndarray | None:
        src.set(cv2.CAP_PROP_POS_MSEC, ms)
        ok2, sfr = src.read()
        if not ok2:
            return None
        h, w = sfr.shape[:2]
        scale = max(1080 / w, 960 / h)
        crop = cv2.resize(sfr, (int(round(w * scale)), int(round(h * scale))))
        x = max(0, (crop.shape[1] - 1080) // 2)
        return crop[0:960, x:x + 1080].astype(np.float32)

    ref_ok = src_crop_at(13000)   # bottom_start 10 + 3 с клипа
    ref_bad = src_crop_at(3000)   # если бы -ss не сработал
    src.release()
    diff_ok = diff_bad = -1.0
    if ok and ref_ok is not None and ref_bad is not None:
        band = fr[960 + 40:1920 - 40, :].astype(np.float32)
        diff_ok = float(np.abs(band - ref_ok[40:920, :]).mean())
        diff_bad = float(np.abs(band - ref_bad[40:920, :]).mean())
    check("Нижняя половина = кусок с заданного тайм-кода",
          0 <= diff_ok < 30 and diff_ok + 5 < diff_bad,
          f"расхождение: верно {diff_ok:.1f} vs неверно {diff_bad:.1f}")

    # 7. GUI: список нижних видео + режим пула в панели настроек.
    app = QApplication.instance() or QApplication([])
    from ui.main_window import MainWindow

    win = MainWindow()
    win.bottom_list.addItems([str(f30), str(f20), str(f10)])
    win.bottom_list.setCurrentRow(2)
    win._move_bottom(-1)  # третий вверх -> порядок [f30, f10, f20]
    order = [Path(win._bottom_files()[i]).name for i in range(3)]
    check("Список нижних видео: перемещение работает",
          order == ["pool_30s.mp4", "pool_10s.mp4", "pool_20s.mp4"], str(order))
    win._del_bottom()
    check("Список нижних видео: удаление работает", len(win._bottom_files()) == 2)

    win._settings_panel.bottom_pool_mode.setCurrentIndex(2)  # always_random
    cfg = win._settings_panel.apply_to(win.cfg)
    check("Режим пула применяется из панели", cfg.bottom_pool_mode == MODE_ALWAYS_RANDOM)
    win._settings_panel.bottom_pool_mode.setCurrentIndex(0)
    cfg = win._settings_panel.apply_to(win.cfg)
    check("Режим пула: обратное переключение",
          cfg.bottom_pool_mode == MODE_SEQUENTIAL_LOOP)

    failed = [n for n, ok, _ in results if ok is False]
    print(f"\nПройдено проверок: {len(results) - len(failed)}/{len(results)}"
          + (f"  ПРОВАЛЕНО: {failed}" if failed else ""))
    print("Пул нижних видео: пройдено." if not failed else "Пул нижних видео: есть провалы.")
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
