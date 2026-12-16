"""Фоновая музыка: громкость, fade in/out, ducking, микс с речью (Этап 4).

Ducking через sidechaincompress: уровень речи (sidechain-вход) зажимает
громкость музыки, когда человек говорит, и отпускает в паузах.
Речь не перекодируется зря: микс собирается в отдельную дорожку (.m4a),
которая потом подменяется в контейнере копированием потока (mux_audio).
"""

from __future__ import annotations

import logging
from pathlib import Path

from config.settings import Settings, settings
from utils.run import parse_out_time, run_ffmpeg

log = logging.getLogger(__name__)

# Внутренний формат микса: стандарт для шортсов.
_MIX_RATE = 48000
_MIX_LAYOUT = "stereo"


def _db_to_linear(db: float) -> float:
    return 10.0 ** (db / 20.0)


def mix_audio(
    speech_video: str | Path,
    music_path: str | Path,
    out_path: str | Path,
    cfg: Settings = settings,
    duration: float | None = None,
    progress=None,
    cancel_event=None,
    music_start: float | None = None,
    music_loop: bool = True,
) -> Path:
    """Речь из speech_video + музыка с fade и ducking -> .m4a.

    - Музыка зацикливается, если короче ролика, и обрезается, если длиннее.
    - music_start — стартовый тайм-код музыки (серия клипов продолжает трек
      с места предыдущего клипа). None = с нуля, зацикливание (старое поведение).
    - duration — длительность итогового ролика (по умолчанию — самого speech_video).
    """
    from core.ffmpeg_check import ensure_ffmpeg
    from core.probe import media_duration, probe
    from utils.run import run_ffmpeg

    has_speech = probe(speech_video).has_audio
    if duration is None:
        duration = media_duration(speech_video)
    fade_out_start = duration - cfg.music_fade_out

    fmt = f"aformat=sample_rates={_MIX_RATE}:channel_layouts={_MIX_LAYOUT}"
    fade = (
        f"afade=t=in:d={cfg.music_fade_in}"
        + (f",afade=t=out:st={fade_out_start:.3f}:d={cfg.music_fade_out}"
           if fade_out_start > 0 else "")
    )
    duck = (
        f"sidechaincompress=threshold={_db_to_linear(cfg.ducking_threshold_db):.6f}"
        f":ratio={cfg.ducking_ratio}:attack={cfg.ducking_attack_ms}"
        f":release={cfg.ducking_release_ms}"
    )

    if has_speech:
        graph = (
            f"[0:a]{fmt},asplit=2[sp][sc];"       # речь: в микс и на сайдчейн
            f"[1:a]{fmt},volume={cfg.music_volume}[mus];"
            f"[mus][sc]{duck}[ducked];"
            f"[ducked]{fade}[bgm];"
            f"[sp][bgm]amix=inputs=2:duration=first:dropout_transition=0:normalize=0[a]"
        )
    else:
        # Речи нет — зажимать нечего, просто музыка с fade.
        log.warning("У основного видео нет аудио: ducking пропущен, только музыка.")
        graph = f"[1:a]{fmt},volume={cfg.music_volume},{fade}[a]"

    ffmpeg = ensure_ffmpeg()["ffmpeg"]
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    music_opts: list[str] = []
    if music_start is None or music_loop:
        music_opts += ["-stream_loop", "-1"]
    if music_start is not None:
        music_opts += ["-ss", f"{music_start:.3f}"]

    args = [
        ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
        "-progress", "pipe:1", "-nostats",
        "-i", str(speech_video),
        *music_opts, "-i", str(music_path),   # музыка — цикл и/или старт с места
        "-filter_complex", graph,
        "-map", "[a]",
        "-t", f"{duration:.3f}",
        "-c:a", "aac", "-b:a", cfg.audio_bitrate,
        str(out),
    ]

    def on_line(line: str) -> None:
        if progress:
            t = parse_out_time(line)
            if t is not None:
                progress(min(1.0, t / duration) if duration else 1.0)

    code, tail = run_ffmpeg(args, on_line=on_line, cancel_event=cancel_event)
    if code != 0:
        raise RuntimeError("ffmpeg (mix_audio) упал:\n" + "\n".join(tail[-30:]))
    log.info("Микс готов: %s (%.2f с)", out, duration)
    return out


def mux_audio(
    video_in: str | Path,
    audio_in: str | Path,
    out_path: str | Path,
) -> Path:
    """Подменить аудиодорожку в контейнере без перекодирования видео."""
    from core.ffmpeg_check import ensure_ffmpeg
    from utils.run import run_ffmpeg

    ffmpeg = ensure_ffmpeg()["ffmpeg"]
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    args = [
        ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
        "-i", str(video_in),
        "-i", str(audio_in),
        "-map", "0:v", "-map", "1:a",
        "-c:v", "copy", "-c:a", "copy",
        "-shortest",
        "-movflags", "+faststart",
        str(out),
    ]
    code, tail = run_ffmpeg(args)
    if code != 0:
        raise RuntimeError("ffmpeg (mux_audio) упал:\n" + "\n".join(tail[-30:]))
    return out
