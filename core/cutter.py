"""Вырезка включённых сегментов и склейка в один ролик (Этап 3).

Используется и как шаг пайплайна (нарезка перед композицией),
и для пересчёта таймингов субтитров: длительность результата равна
сумме включённых сегментов — ровно как в core.timeline.map_words.
"""

from __future__ import annotations

from pathlib import Path

from config.settings import Settings, settings
from core.probe import probe
from core.segments import Segment
from utils.run import run_ffmpeg


def cut_segments(
    video: str | Path,
    segments: list[Segment],
    out_path: str | Path,
    cfg: Settings = settings,
) -> Path:
    """Вырезать включённые сегменты и склеить. Звук тоже режется и склеивается.

    Если в исходнике нет аудиодорожки — режется только видео.
    """
    from core.ffmpeg_check import ensure_ffmpeg

    enabled = sorted((s for s in segments if s.enabled), key=lambda s: s.start)
    if not enabled:
        raise ValueError("Нет включённых сегментов — резать нечего.")

    has_audio = probe(video).has_audio

    chains: list[str] = []
    for i, s in enumerate(enabled):
        a, b = f"{s.start:.3f}", f"{s.end:.3f}"
        chains.append(f"[0:v]trim=start={a}:end={b},setpts=PTS-STARTPTS[v{i}]")
        if has_audio:
            chains.append(f"[0:a]atrim=start={a}:end={b},asetpts=PTS-STARTPTS[a{i}]")

    vcat = "".join(f"[v{i}]" for i in range(len(enabled))) \
        + f"concat=n={len(enabled)}:v=1:a=0[v]"
    graph = ";".join(chains) + ";" + vcat
    if has_audio:
        acat = "".join(f"[a{i}]" for i in range(len(enabled))) \
            + f"concat=n={len(enabled)}:v=0:a=1[a]"
        graph += ";" + acat

    ffmpeg = ensure_ffmpeg()["ffmpeg"]
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    args = [
        ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
        "-i", str(video),
        "-filter_complex", graph,
        "-map", "[v]",
    ]
    if has_audio:
        args += ["-map", "[a]", "-c:a", "aac", "-b:a", cfg.audio_bitrate]
    args += [
        "-c:v", "libx264", "-preset", cfg.preset, "-crf", str(cfg.crf),
        "-pix_fmt", "yuv420p",
        "-movflags", "+faststart",
        str(out),
    ]
    code, tail = run_ffmpeg(args)
    if code != 0:
        raise RuntimeError("ffmpeg (вырезка сегментов) упал:\n" + "\n".join(tail[-30:]))
    return out
