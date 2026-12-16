"""Генерация ДЛИННОГО тестового исходника для серии клипов.

Схема (~26.4 с): 6 блоков по 4.4 с, каждый блок = [тишина 0.4][фраза ~1.5][тишина 2.5].
Видео: 7 кусков по 4 с, чередуются серый (статика) и testsrc2 (движение).
Фразы пронумерованы («Один.» ... «Шесть.») — по ним удобно проверять,
что клипы режутся по границам фраз, а не посреди слова.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.ffmpeg_check import ensure_ffmpeg  # noqa: E402
from tests.make_speech_clip import _speak_wav  # noqa: E402
from utils.run import run_tool  # noqa: E402

SENTENCES = ["Один.", "Два.", "Три.", "Четыре.", "Пять.", "Шесть."]
BLOCK_SEC = 4.4  # 0.4 тишина + фраза (до 1.5) + 2.5 тишина


def make_series_clip(out_path: Path) -> Path:
    tmp = out_path.parent
    tmp.mkdir(parents=True, exist_ok=True)

    # 1. Фразы в WAV через SAPI.
    wavs: list[Path] = []
    for i, text in enumerate(SENTENCES):
        wav = tmp / f"series_s{i}.wav"
        if not wav.exists():
            _speak_wav(wav, text)
        wavs.append(wav)

    # 2. Аудио: блоки [тишина 0.4][фраза ровно 1.5][тишина 2.5], склеенные подряд.
    n = len(wavs)
    chains = []
    concat_inputs = []
    for i in range(n):
        chains.append(
            f"[{i}:a]aformat=sample_rates=16000:channel_layouts=mono,"
            f"apad=whole_dur=1.5,atrim=0:1.5,asetpts=PTS-STARTPTS[s{i}]"
        )
        chains.append(f"aevalsrc=0:s=16000:c=mono:d=0.4[z{i}a]")
        chains.append(f"aevalsrc=0:s=16000:c=mono:d=2.5[z{i}b]")
        concat_inputs += [f"[z{i}a]", f"[s{i}]", f"[z{i}b]"]
    graph = ";".join(chains) + ";" + "".join(concat_inputs) + f"concat=n={n * 3}:v=0:a=1[a]"

    audio_wav = tmp / "series_audio.wav"
    inputs = []
    for wav in wavs:
        inputs += ["-i", str(wav)]
    cp = run_tool([
        ensure_ffmpeg()["ffmpeg"], "-y", "-hide_banner", "-loglevel", "error",
        *inputs, "-filter_complex", graph, "-map", "[a]", str(audio_wav),
    ])
    if cp.returncode != 0:
        raise RuntimeError(f"Не удалось собрать аудио серии:\n{cp.stderr[-500:]}")

    # 3. Видео: чередование статики и движения по 4 с.
    chunks = []
    for i in range(7):
        src = ("color=c=gray:size=640x360:rate=30:duration=4" if i % 2 == 0
               else "testsrc2=size=640x360:rate=30:duration=4")
        chunks.append(["-f", "lavfi", "-i", src])
    cmd = [ensure_ffmpeg()["ffmpeg"], "-y", "-hide_banner", "-loglevel", "error"]
    for c in chunks:
        cmd += c
    cmd += [
        "-filter_complex", f"concat=n={len(chunks)}:v=1:a=0[v]",
        "-map", "[v]", "-c:v", "libx264", "-pix_fmt", "yuv420p",
        str(tmp / "series_video.mp4"),
    ]
    cp = run_tool(cmd)
    if cp.returncode != 0:
        raise RuntimeError(f"Не удалось собрать видео серии:\n{cp.stderr[-500:]}")

    # 4. Склейка (короче аудио — по нему).
    cp = run_tool([
        ensure_ffmpeg()["ffmpeg"], "-y", "-hide_banner", "-loglevel", "error",
        "-i", str(tmp / "series_video.mp4"), "-i", str(audio_wav),
        "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac", "-shortest",
        str(out_path),
    ])
    if cp.returncode != 0:
        raise RuntimeError(f"Не удалось склеить клип:\n{cp.stderr[-500:]}")
    return out_path


if __name__ == "__main__":
    out = ROOT / "tests" / "tmp" / "series_test.mp4"
    print(make_series_clip(out))
