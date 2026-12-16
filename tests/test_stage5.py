"""Консольный смоук-тест Этапа 5: GUI без дисплея (QT_QPA_PLATFORM=offscreen).

Проверяет то, что автоматизируется честно:
1) главное окно строится и перерисовывается (paintEvent таймлайна);
2) выбор файлов подключает превью и делает «Экспорт» недоступным до анализа;
3) AnalyzeWorker находит сегменты и включает «Экспорт»;
4) геометрия таймлайна: края сегментов находятся, клик-зона вычисляется;
5) панель настроек синхронизируется с Settings (туда-обратно);
6) ExportWorker собирает итоговый файл (1080x1920, со звуком);
7) отмена рендера не падает и не создаёт файл.

Интерактив (перетаскивание границ мышью, диалоги) проверяется вручную.
Запуск:
    .venv\\Scripts\\python.exe tests\\test_stage5.py
"""

from __future__ import annotations

import os
import sys
from dataclasses import replace
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")  # головной режим

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QPoint  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from config.settings import load_settings, save_settings  # noqa: E402
from core.probe import probe  # noqa: E402
from tests.make_speech_clip import make_speech_clip  # noqa: E402
from ui.main_window import MainWindow  # noqa: E402
from ui.workers import AnalyzeWorker, ExportWorker  # noqa: E402
from utils.logging_setup import setup_logging  # noqa: E402

results: list[tuple[str, bool | None, str]] = []


def check(name: str, ok: bool | None, detail: str = "") -> None:
    results.append((name, ok, detail))
    mark = "OK" if ok else ("SKIP" if ok is None else "FAIL")
    print(f"[{mark}] {name}" + (f" — {detail}" if detail else ""))


def main() -> int:
    setup_logging(ROOT / "logs")
    print("=== Этап 5: GUI (headless smoke) ===\n")

    app = QApplication.instance() or QApplication([])
    check("QApplication создан (offscreen)", True)

    # 0. Материалы.
    clip = ROOT / "tests" / "tmp" / "speech_test.mp4"
    if not clip.exists():
        make_speech_clip(clip)
    bottom = ROOT / "tests" / "tmp" / "bottom_test.mp4"
    music = ROOT / "tests" / "tmp" / "music_test.wav"

    # 1-2. Окно и выбор файлов.
    win = MainWindow()
    win.resize(1200, 800)
    win.ed_main.setText(str(clip))
    win.bottom_list.addItem(str(bottom))
    win.ed_music.setText(str(music))
    win.preview.grab()      # форсирует paintEvent всех детей
    win.timeline.grab()
    check("Окно построено и перерисовано", True)
    check("Превью подключено к видео", win.preview._duration > 0)
    check("Экспорт недоступен до анализа", not win.btn_export.isEnabled())

    # 3. Анализ (работер выполняется синхронно в текущем потоке).
    worker = AnalyzeWorker(str(clip), win.cfg)
    worker.progress.connect(win._on_progress)
    worker.finished_ok.connect(win._on_analyzed)
    worker.failed.connect(win._on_failed)
    worker.run()  # сигналы прямые: обработчики сработали внутри run()
    check("Анализ нашёл сегменты",
          win._plan is not None and len(win._plan.segments) > 0)
    check("Экспорт доступен после анализа", win.btn_export.isEnabled())

    # 4. Геометрия таймлайна.
    win.timeline.resize(800, 100)
    seg = win._plan.segments[0]
    mid_x = win.timeline._t2x((seg.start + seg.end) / 2)
    edge = win.timeline._edge_at(QPoint(win.timeline._t2x(seg.start) + 2, 60))
    check("Край сегмента находится для перетаскивания", edge == (0, "start"))
    inside = win.timeline._seg_at(QPoint(mid_x, 60))
    check("Тело сегмента определяется для клика", inside == 0)

    # Включение/выключение сегмента влияет на длительность.
    total_on = win._plan.total_duration
    win._plan.segments[0].enabled = not win._plan.segments[0].enabled
    total_off = win._plan.total_duration
    check("Сегмент вкл/выкл меняет длительность",
          abs(total_off - (total_on - win._plan.segments[0].duration)) < 1e-9)
    win._plan.segments[0].enabled = not win._plan.segments[0].enabled

    # 5. Панель настроек: виджеты -> Settings -> виджеты.
    win._settings_panel.music_volume.setValue(55)
    win._settings_panel.divider_enabled.setChecked(True)
    win._settings_panel.divider_height.setValue(8)
    win._settings_panel.divider_color.set_color("#FF0000")
    win._settings_panel.subtitle_words.setValue(2)
    cfg = win._settings_panel.apply_to(win.cfg)
    check("Настройки применяются из панели",
          cfg.music_volume == 0.55 and cfg.divider_enabled
          and cfg.divider_height == 8 and cfg.divider_color == "#FF0000"
          and cfg.subtitle_words == 2)
    preset_path = ROOT / "output" / "stage5_preset.json"
    save_settings(cfg, preset_path)
    loaded = load_settings(preset_path)
    check("Пресет сохраняется и загружается", loaded == cfg)
    win._settings_panel.music_volume.setValue(10)
    win._settings_panel.load_from(win.cfg)
    check("Панель перечитывает настройки", win._settings_panel.music_volume.value() == 55)

    # 6. Экспорт (синхронно).
    out = ROOT / "output" / "stage5_export.mp4"
    ew = ExportWorker(str(clip), str(bottom), str(music), win._plan,
                      win._analysis.words, replace(win.cfg), str(out))
    ew.progress.connect(win._on_progress)
    ew.finished_ok.connect(lambda p: None)
    ew.run()
    ok_file = out.is_file() and out.stat().st_size > 100_000
    info = probe(out) if ok_file else None
    check("Экспорт собрал итоговый ролик",
          info is not None and (info.width, info.height) == (1080, 1920) and info.has_audio,
          str(info) if info else "файла нет")

    # 7. Отмена: флаг ставим ДО запуска — рендер должен прерваться.
    out2 = ROOT / "output" / "stage5_cancelled.mp4"
    if out2.exists():
        out2.unlink()
    ew2 = ExportWorker(str(clip), str(bottom), str(music), win._plan,
                       win._analysis.words, replace(win.cfg), str(out2))
    ew2.cancel()
    cancelled_flag = []
    ew2.cancelled.connect(lambda: cancelled_flag.append(True))
    try:
        ew2.run()
        check("Отмена рендера", not out2.exists() and bool(cancelled_flag))
    except Exception as e:  # noqa: BLE001
        check("Отмена рендера", False, str(e))

    failed = [n for n, ok, _ in results if ok is False]
    print(f"\nПройдено проверок: {len(results) - len(failed)}/{len(results)}"
          + (f"  ПРОВАЛЕНО: {failed}" if failed else ""))
    print("Этап 5 пройден." if not failed else "Этап 5: есть провалы.")
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
