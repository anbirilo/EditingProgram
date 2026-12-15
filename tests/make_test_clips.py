"""Генерация тестовых клипов через lavfi — чтобы этап 1 можно было
проверить даже без своих исходников.

- main:   12 с, 1280x720, тестовая таблица с движением + звук-синус 440 Гц
- bottom: 6 с, 1920x1080, SMPTE-полосы без звука (короче основного —
  чтобы проверить зацикливание нижнего видео)
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.ffmpeg_check import ensure_ffmpeg  # noqa: E402
from utils.run import run_tool  # noqa: E402

MAIN_SECONDS = 12
BOTTOM_SECONDS = 6


def make_main_clip(out_path: str | Path) -> Path:
    args = [
        ensure_ffmpeg()["ffmpeg"], "-y", "-hide_banner", "-loglevel", "error",
        "-f", "lavfi", "-i", f"testsrc2=size=1280x720:rate=30:duration={MAIN_SECONDS}",
        "-f", "lavfi", "-i", f"sine=frequency=440:duration={MAIN_SECONDS}",
        "-shortest", "-t", str(MAIN_SECONDS),
        "-c:v", "libx264", "-preset", "fast", "-pix_fmt", "yuv420p",
        "-c:a", "aac",
        str(out_path),
    ]
    cp = run_tool(args)
    if cp.returncode != 0:
        raise RuntimeError(f"Не удалось создать тестовый клип:\n{cp.stderr}")
    return Path(out_path)


def make_bottom_clip(out_path: str | Path) -> Path:
    args = [
        ensure_ffmpeg()["ffmpeg"], "-y", "-hide_banner", "-loglevel", "error",
        "-f", "lavfi", "-i", f"smptebars=size=1920x1080:rate=30:duration={BOTTOM_SECONDS}",
        "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo",
        "-shortest", "-t", str(BOTTOM_SECONDS),
        "-c:v", "libx264", "-preset", "fast", "-pix_fmt", "yuv420p",
        "-c:a", "aac",
        str(out_path),
    ]
    cp = run_tool(args)
    if cp.returncode != 0:
        raise RuntimeError(f"Не удалось создать тестовый клип:\n{cp.stderr}")
    return Path(out_path)


if __name__ == "__main__":
    tmp = Path(__file__).parent / "tmp"
    tmp.mkdir(exist_ok=True)
    print(make_main_clip(tmp / "main_test.mp4"))
    print(make_bottom_clip(tmp / "bottom_test.mp4"))
