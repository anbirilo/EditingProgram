"""Распознавание речи через faster-whisper: слова с таймингами.

Модель загружается лениво и кешируется — в GUI (этап 5) анализ
запускается многократно, пересоздавать модель на каждый клик нельзя.
"""

from __future__ import annotations

import logging
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from config.settings import Settings, settings

log = logging.getLogger(__name__)

_model_cache: dict[str, object] = {}


@dataclass
class Word:
    start: float
    end: float
    text: str

    def __str__(self) -> str:
        return f"[{self.start:7.2f}-{self.end:7.2f}] {self.text}"


def _bundled_model_dir(name: str) -> Path | None:
    """Локальная копия модели в комплекте: models/<имя> рядом с программой.

    Есть в переносимой сборке (PyInstaller кладёт её в _MEIPASS) и в корне
    проекта при запуске из исходников. Если папка с model.bin найдена —
    интернет для анализа не нужен.
    """
    candidates: list[Path] = []
    if getattr(sys, "frozen", False):
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            candidates.append(Path(meipass) / "models" / name)
        candidates.append(Path(sys.executable).parent / "models" / name)
    candidates.append(Path(__file__).resolve().parents[1] / "models" / name)
    for c in candidates:
        if (c / "model.bin").is_file():
            return c
    return None


def _get_model(cfg: Settings):
    """Загрузить (или взять из кеша) whisper-модель: из комплекта или с HF."""
    key = f"{cfg.whisper_model}:{cfg.whisper_compute}"
    if key not in _model_cache:
        from faster_whisper import WhisperModel

        bundled = _bundled_model_dir(cfg.whisper_model)
        model_ref = bundled or cfg.whisper_model
        log.info("Загрузка whisper-модели %s (%s, %s)...", model_ref, cfg.whisper_compute,
                 "из комплекта" if bundled else "с HuggingFace")
        _model_cache[key] = WhisperModel(
            str(model_ref),
            device="cpu",
            compute_type=cfg.whisper_compute,
        )
    return _model_cache[key]


def _decode_audio_16k(path: Path) -> "np.ndarray":  # type: ignore[name-defined]
    """Декодировать звук в float32 mono 16 kHz нашим ffmpeg.

    Почему не штатный decode_audio faster-whisper: тот использует PyAV,
    а на Python 3.14 ставится только PyAV 19, несовместимый с
    faster-whisper 1.2.1 (av.open потерял metadata_errors). Мы и так
    зависим от системного ffmpeg — декодируем им же, массив уходит прямо
    в model.transcribe (штатный режим).
    """
    import numpy as np

    from core.ffmpeg_check import ensure_ffmpeg

    cp = subprocess.run(
        [ensure_ffmpeg()["ffmpeg"], "-v", "error", "-i", str(path),
         "-f", "f32le", "-ac", "1", "-ar", "16000", "-"],
        capture_output=True,
    )
    if cp.returncode != 0 or not cp.stdout:
        err = cp.stderr.decode("utf-8", "replace")[-400:]
        raise RuntimeError(f"ffmpeg не смог декодировать аудио из {path}:\n{err}")
    return np.frombuffer(cp.stdout, dtype=np.float32)


def transcribe(video_path: str | Path, cfg: Settings = settings) -> list[Word]:
    """Распознать речь и вернуть слова с таймингами (секунды)."""
    model = _get_model(cfg)
    audio = _decode_audio_16k(Path(video_path))
    segments, info = model.transcribe(
        audio,
        word_timestamps=True,
        language=cfg.whisper_language,
        vad_filter=True,   # отрезаем тишину до распознавания — быстрее и чище
    )
    log.info("Язык речи: %s (p=%.2f)", info.language, info.language_probability)

    words: list[Word] = []
    for seg in segments:
        for w in seg.words or []:
            text = w.word.strip()
            if text:
                words.append(Word(start=float(w.start), end=float(w.end), text=text))
    log.info("Распознано слов: %d", len(words))
    return words
