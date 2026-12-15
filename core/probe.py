"""Метаданные видео через ffprobe (длительность, fps, разрешение, кодеки)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path


@dataclass
class VideoInfo:
    path: str
    duration: float        # секунды
    width: int
    height: int
    fps: float
    vcodec: str
    has_audio: bool
    acodec: str | None = None
    sample_rate: int | None = None

    def __str__(self) -> str:
        audio = f"{self.acodec} {self.sample_rate} Hz" if self.has_audio else "нет"
        return (
            f"{Path(self.path).name}: {self.width}x{self.height} @ {self.fps:.3f} fps, "
            f"{self.duration:.2f} с, видео {self.vcodec}, аудио: {audio}"
        )


def _parse_fps(stream: dict) -> float:
    """fps приходит дробью вида '30000/1001' — считаем её."""
    for key in ("avg_frame_rate", "r_frame_rate"):
        frac = stream.get(key, "0/0")
        num, _, den = frac.partition("/")
        num = float(num or 0)
        den = float(den or 1)
        if num > 0 and den > 0:
            return num / den
    return 0.0


def probe(path: str | Path) -> VideoInfo:
    """Получить метаданные видеофайла. Бросает FileNotFoundError/RuntimeError."""
    from core.ffmpeg_check import ensure_ffmpeg
    from utils.run import run_tool

    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"Файл не найден: {path}")

    cp = run_tool([
        ensure_ffmpeg()["ffprobe"],
        "-v", "error",
        "-print_format", "json",
        "-show_format", "-show_streams",
        str(path),
    ])
    if cp.returncode != 0:
        raise RuntimeError(f"ffprobe не смог прочитать {path}:\n{cp.stderr.strip()}")

    data = json.loads(cp.stdout)
    fmt = data.get("format", {})

    vinfo = ainfo = None
    for s in data.get("streams", []):
        if s.get("codec_type") == "video" and vinfo is None:
            vinfo = s
        elif s.get("codec_type") == "audio" and ainfo is None:
            ainfo = s

    if vinfo is None:
        raise RuntimeError(f"В файле нет видеодорожки: {path}")

    duration = float(fmt.get("duration") or vinfo.get("duration") or 0)
    return VideoInfo(
        path=str(path),
        duration=duration,
        width=int(vinfo.get("width", 0)),
        height=int(vinfo.get("height", 0)),
        fps=round(_parse_fps(vinfo), 3),
        vcodec=vinfo.get("codec_name", "?"),
        has_audio=ainfo is not None,
        acodec=ainfo.get("codec_name") if ainfo else None,
        sample_rate=int(ainfo["sample_rate"]) if ainfo and ainfo.get("sample_rate") else None,
    )


def media_duration(path: str | Path) -> float:
    """Длительность любого медиафайла (видео ИЛИ аудио) через ffprobe."""
    from core.ffmpeg_check import ensure_ffmpeg
    from utils.run import run_tool

    cp = run_tool([
        ensure_ffmpeg()["ffprobe"],
        "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        str(path),
    ])
    try:
        return float(cp.stdout.strip())
    except (ValueError, AttributeError) as e:
        raise RuntimeError(f"Не удалось узнать длительность {path}: {cp.stderr.strip()}") from e
