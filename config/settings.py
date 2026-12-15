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

    # --- Кодирование (libx264) ---
    crf: int = 18            # качество: меньше = лучше картинка
    preset: str = "medium"   # скорость/степень сжатия
    audio_bitrate: str = "192k"

    # --- Пути к ffmpeg (None => автопоиск в PATH и типовых местах) ---
    ffmpeg_path: str | None = None
    ffprobe_path: str | None = None

    # --- Каталоги ---
    output_dir: str = "output"
    logs_dir: str = "logs"

    def half_height(self) -> int:
        """Высота верхней и нижней половины кадра."""
        return self.out_height // 2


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
