"""Центральный конфиг приложения.

Все параметры (размеры, пороги, стили) выносятся сюда, а не в код.
На этапах 2-5 сюда же добавятся настройки нарезки, субтитров и звука.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, fields
from pathlib import Path


@dataclass
class Settings:
    # --- Выходной кадр (9:16) ---
    out_width: int = 1080
    out_height: int = 1920
    out_fps: float = 30.0

    # --- Кодирование (libx264 или аппаратный NVENC/QSV, см. core/encoder.py) ---
    crf: int = 18            # качество: меньше = лучше картинка
    preset: str = "medium"   # скорость/степень сжатия (только libx264)
    audio_bitrate: str = "192k"
    encoder: str = "auto"    # auto / libx264 / h264_nvenc / h264_qsv

    # --- Пути к ffmpeg (None => автопоиск в PATH и типовых местах) ---
    ffmpeg_path: str | None = None
    ffprobe_path: str | None = None

    # --- Каталоги ---
    output_dir: str = "output"
    logs_dir: str = "logs"

    # --- Этап 2: распознавание речи ---
    whisper_model: str = "tiny"          # tiny / base / small / medium...
    whisper_language: str | None = None  # None = автоопределение; "ru", "en"...
    whisper_compute: str = "int8"        # int8 на CPU быстрее и точности tiny не портит

    # --- Этап 2: детекция тишины (ffmpeg silencedetect) ---
    silence_threshold_db: float = -35.0  # всё тише этого уровня — тишина
    silence_min_duration: float = 0.6    # паузы короче этого не считаем тишиной

    # --- Этап 2: детекция движения (OpenCV, разница кадров) ---
    motion_sample_fps: float = 5.0   # частота выборки кадров при анализе
    motion_threshold: float = 2.0    # min средняя разность кадров (0-255); ниже порога — «мёртвый» кадр
    motion_merge_gap: float = 0.5    # промежутки короче этого между активными участками схлопываем

    # --- Этап 2: сборка сегментов ---
    speech_padding: float = 0.15     # отступ до/после речи, чтобы не съедать начало слова
    motion_padding: float = 0.30     # отступ вокруг активной картинки
    merge_gap: float = 0.40          # сегменты с зазором меньше этого склеиваются
    min_segment_len: float = 0.80    # короче — выбрасываем
    target_duration: float = 60.0    # желаемая длительность итогового ролика, с

    # --- Этап 3: динамические субтитры (ASS) ---
    subtitle_words: int = 3            # слов на экране (2-4)
    subtitle_group_gap: float = 0.60   # пауза между словами больше этого — новая группа
    subtitle_font: str = "Arial"
    subtitle_font_size: int = 64       # в пикселях выходного кадра 1080x1920
    subtitle_bold: bool = True
    subtitle_text_color: str = "#FFFFFF"       # обычное слово
    subtitle_highlight_color: str = "#FFD400"  # текущее слово
    subtitle_outline_color: str = "#000000"
    subtitle_outline_width: float = 4.0
    subtitle_alignment: int = 2      # ASS-нотация (numpad): 2 = низ по центру
    subtitle_margin_v: int = 20      # отступ текста НАД линией стыка видео, px

    # --- Раскладка кадра (без blur-фона) ---
    top_ratio: float = 0.5           # доля высоты кадра под верхнее видео (0.2-0.8)

    # --- Разделитель между видео ---
    divider_enabled: bool = False    # линия рисуется поверх стыка, видео не сдвигает
    divider_height: int = 6          # толщина линии, px
    divider_color: str = "#FFFFFF"   # цвет линии (#RRGGBB)

    # --- Этап 4: фоновая музыка и ducking ---
    music_volume: float = 0.30           # громкость музыки 0..1 (относительно речи)
    music_fade_in: float = 1.0           # плавный старт, с
    music_fade_out: float = 1.5          # плавный финиш, с
    ducking_threshold_db: float = -26.0  # уровень речи (dBFS), при котором зажимается музыка
    ducking_ratio: float = 8.0           # сила зажатия (во сколько раз)
    ducking_attack_ms: float = 5.0       # скорость понижения
    ducking_release_ms: float = 350.0    # скорость возврата после речи

    # --- Серия клипов из одного длинного исходника ---
    series_clip_duration: float = 60.0   # целевая длительность клипа, с
    series_tolerance: float = 8.0        # допустимое отклонение ±с
    series_min_last: float = 15.0        # минимальная длина последнего клипа, с
    series_merge_last: bool = True       # короткий хвост: присоединить (True) / отбросить (False)
    bottom_pool_mode: str = "sequential_loop"  # sequential_loop / sequential_random / always_random
    music_series_mode: str = "continue"  # continue (продолжать трек) / random (случайный фрагмент)

    def half_height(self) -> int:
        """Высота верхней и нижней половины кадра."""
        return self.out_height // 2

    def top_split_height(self) -> int:
        """Высота верхней части кадра по top_ratio (чётная, чтобы crop не ломался)."""
        h = round(self.out_height * self.top_ratio)
        return max(2, min(self.out_height - 2, h // 2 * 2))

    def bottom_split_height(self) -> int:
        """Высота нижней части кадра (дополняет верх до out_height)."""
        return self.out_height - self.top_split_height()


def save_settings(cfg: Settings, path: str | Path) -> None:
    """Сохранить настройки в JSON (с этого начнутся пресеты на этапе 5)."""
    Path(path).write_text(
        json.dumps(asdict(cfg), indent=2, ensure_ascii=False),
        encoding="utf-8",
    )


def load_settings(path: str | Path) -> Settings:
    """Загрузить настройки из JSON, игнорируя неизвестные ключи."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    known = {f.name for f in fields(Settings)}
    return Settings(**{k: v for k, v in data.items() if k in known})


# Дефолтный экземпляр, используемый по умолчанию во всём приложении.
settings = Settings()
