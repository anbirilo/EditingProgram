# VerticalCut (рабочее название)

Десктопное приложение для сборки коротких вертикальных роликов **9:16 (1080x1920)**:

- верх — нарезка основного видео с динамическими субтитрами;
- низ — зацикленное «залипательное» фоновое видео;
- фон за основным видео — размытая увеличенная копия того же видео;
- фоновая музыка с автопонижением громкости под речью (ducking).

Стек: **Python 3.11+ / PySide6 / FFmpeg (subprocess) / faster-whisper / OpenCV**.

## Статус этапов

- [x] Этап 1. Каркас и FFmpeg-обвязка
- [x] Этап 2. Умная нарезка основного видео
- [x] Этап 3. Динамические субтитры
- [x] Этап 4. Фон, нижнее видео и музыка
- [ ] Этап 5. GUI
- [ ] Этап 6. Полировка

## Установка

1. **Python 3.11+** — проверка: `py --version`
2. **FFmpeg** (нужны и `ffmpeg`, и `ffprobe`):
   ```
   winget install Gyan.FFmpeg
   ```
   После установки открой новый терминал. Если путь не подхватился,
   пропиши его в `config/settings.py` (`Settings.ffmpeg_path`).
3. **Виртуальное окружение** (из корня проекта):
   ```
   py -3 -m venv .venv
   .venv\Scripts\activate
   pip install -r requirements.txt
   ```
   На этапе 1 сторонних пакетов нет — только stdlib.

## Проверка этапа 1

```
.venv\Scripts\python.exe tests\test_stage1.py
```

Скрипт: проверит ffmpeg → сгенерирует два тестовых клипа (lavfi) →
покажет их метаданные → соберёт `output/stage1_vertical.mp4` (1080x1920,
два видео друг над другом) → проверит размер/длительность/звук.

## Проверка этапа 2

```
.venv\Scripts\python.exe tests\test_stage2.py
```

Скрипт сам собирает тестовый клип с речью (синтез Windows SAPI), движением
и тишиной, затем проверяет всю цепочку нарезки. Первый запуск скачивает
whisper-модель `tiny` (~75 МБ) — нужна сеть, дальше работает офлайн.

### Как устроена нарезка (core/analyzer.py)

1. `core/silence.py` — паузы через `ffmpeg silencedetect` (порог и мин. длина в конфиге).
2. `core/motion.py` — «мёртвые» кадры через разницу кадров (OpenCV, выборка 5 fps).
3. `core/asr.py` — слова с таймингами через faster-whisper.
4. `core/segments.py` — объединяет речь и движение: отступы (padding),
   склейка близких, границы не режут слова, отсечение коротких,
   при переборе целевой длительности остаются самые «интересные» сегменты.

Результат — `SegmentPlan`: список `Segment(start, end, enabled, reason)`.
Сохраняется в JSON и правится руками:

```json
{
  "version": 1,
  "video": "D:/video/input.mp4",
  "segments": [
    {"start": 0.25, "end": 8.5, "enabled": true, "reason": "речь+движение"},
    {"start": 9.67, "end": 12.97, "enabled": false, "reason": "речь+движение"}
  ]
}
```

## Проверка этапа 3

```
.venv\Scripts\python.exe tests\test_stage3.py
```

Полная цепочка: сегменты → вырезка/склейка (`core/cutter.py`) → пересчёт
таймингов слов (`core/timeline.py`) → вертикальный кадр → генерация ASS
(`core/subtitles.py`) → вшивание через libass. Итог:
`output/stage3_final.mp4`, превью-кадры `output/stage3_preview_*.png`.

Стиль субтитров задаётся в `config/settings.py` (`subtitle_*`): шрифт,
размер, цвета (#RRGGBB), обводка, выравнивание и отступ (позиция над
стыком половин — `subtitle_margin_v=980`).

## Проверка этапа 4

```
.venv\Scripts\python.exe tests\test_stage4.py
```

Полный конвейер сборки: нарезка → `compose_frame` (blur-фон + основное
+ зацикленное нижнее без звука) → вшивание субтитров → `mix_audio`
(громкость, fade in/out, ducking через `sidechaincompress`) → `mux_audio`
(подмена звука без перекодирования видео). Итог: `output/stage4_final.mp4`.

Параметры этапа в `config/settings.py`: `blur_sigma` / `blur_downscale`
(сила и скорость размытия фона), `music_volume`, `music_fade_in/out`,
`ducking_*` (порог в dBFS, ratio, attack/release).

## Совместимость (Python 3.14)

- `faster-whisper` 1.2.1 несовместим с `huggingface_hub` 2.x → пин `huggingface-hub<2.0`.
- Декодирование аудио для whisper идёт нашим ffmpeg в PCM (PyAV 19 под 3.14
  несовместим с faster-whisper) — см. `core/asr.py::_decode_audio_16k`.

## Структура проекта

```
config/    настройки (все пороги и размеры — здесь)
core/      ffmpeg-обвязка: проверка, метаданные, сборка кадра, нарезка, субтитры
ui/        GUI (PySide6, с этапа 5)
utils/     subprocess-обёртки, логирование
tests/     консольные проверки этапов, генератор тестовых клипов
output/    результаты рендера (в git не попадает)
```
