"""Генерация тестового клипа с РЕЧЬЮ для проверки нарезки (Этап 2).

Схема клипа (~13.5 с, 640x360, 30 fps):
  видео:  серый статичный 0-4с  |  testsrc2 (движение) 4-8с  |  серый статичный 8-13.5с
  звук:   тишина 0-0.5с | фраза 1 ~0.5-3.5с | тишина 4-9с | фраза 2 ~9-12.5с

Речь синтезируется штатным движком Windows SAPI (System.Speech) — офлайн,
без сторонних зависимостей. Выбирается русский голос, если он установлен,
иначе английская фраза голосом по умолчанию.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.ffmpeg_check import ensure_ffmpeg  # noqa: E402
from utils.run import run_tool  # noqa: E402

RU_TEXT = "Привет, это тест распознавания речи. А это вторая фраза после паузы."
EN_TEXT = "Hello, this is a speech recognition test. And this is phrase two."

# Тайминги раскладки (сек) — на них опирается тест.
SCHEME = {
    "motion_zone": (4.0, 8.0),
    "silence_zone": (4.5, 8.5),  # примерно здесь детектор должен найти тишину
}


def _speak_wav(wav_path: Path, text: str) -> None:
    """Синтез речи в WAV через Windows SAPI."""
    ps = (
        "Add-Type -AssemblyName System.Speech; "
        "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
        "$ru = $s.GetInstalledVoices() | "
        "Where-Object { $_.VoiceInfo.Culture.Name -like 'ru*' } | Select-Object -First 1; "
        f"$s.SetOutputToWaveFile('{wav_path}'); "
        f"if ($ru) {{ $s.SelectVoice($ru.VoiceInfo.Name); $s.Speak('{text}') }} "
        f"else {{ $s.Speak('{EN_TEXT}') }}; "
        "$s.Dispose()"
    )
    cp = run_tool(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
                   "-Command", ps], timeout=120)
    if not wav_path.exists() or wav_path.stat().st_size < 1000:
        raise RuntimeError(f"SAPI не создал WAV ({cp.stderr.strip()[-300:]})")


def make_speech_clip(out_path: Path) -> Path:
    """Собрать тестовый клип с речью, движением и тишиной."""
    from core.probe import probe

    tmp = out_path.parent
    tmp.mkdir(parents=True, exist_ok=True)

    # 1. Две фразы в WAV.
    speak1, speak2 = tmp / "sapi1.wav", tmp / "sapi2.wav"
    _speak_wav(speak1, RU_TEXT)
    _speak_wav(speak2, RU_TEXT)

    # 2. Аудио-дорожка: [тишина 0.5][фраза1 -> ровно 4с][тишина 5][фраза2 -> 4с].
    audio_wav = tmp / "speech_audio.wav"
    graph = (
        "aevalsrc=0:s=16000:c=mono:d=0.5[z0];"
        "[0:a]aformat=sample_rates=16000:channel_layouts=mono,"
        "apad=whole_dur=4,atrim=0:4,asetpts=PTS-STARTPTS[a1];"
        "aevalsrc=0:s=16000:c=mono:d=5[z2];"
        "[1:a]aformat=sample_rates=16000:channel_layouts=mono,"
        "apad=whole_dur=4,atrim=0:4,asetpts=PTS-STARTPTS[a2];"
        "[z0][a1][z2][a2]concat=n=4:v=0:a=1[a]"
    )
    cp = run_tool([
        ensure_ffmpeg()["ffmpeg"], "-y", "-hide_banner", "-loglevel", "error",
        "-i", str(speak1), "-i", str(speak2),
        "-filter_complex", graph, "-map", "[a]", str(audio_wav),
    ])
    if cp.returncode != 0:
        raise RuntimeError(f"Не удалось собрать аудио-дорожку:\n{cp.stderr[-500:]}")

    # 3. Видео-дорожка: статика -> движение -> статика.
    video_mp4 = tmp / "speech_video.mp4"
    cp = run_tool([
        ensure_ffmpeg()["ffmpeg"], "-y", "-hide_banner", "-loglevel", "error",
        "-f", "lavfi", "-i", "color=c=gray:size=640x360:rate=30:duration=4",
        "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30:duration=4",
        "-f", "lavfi", "-i", "color=c=gray:size=640x360:rate=30:duration=6",
        "-filter_complex", "[0][1][2]concat=n=3:v=1:a=0[v]",
        "-map", "[v]", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(video_mp4),
    ])
    if cp.returncode != 0:
        raise RuntimeError(f"Не удалось собрать видео-дорожку:\n{cp.stderr[-500:]}")

    # 4. Склейка дорожек (короче аудио — по нему и режем).
    cp = run_tool([
        ensure_ffmpeg()["ffmpeg"], "-y", "-hide_banner", "-loglevel", "error",
        "-i", str(video_mp4), "-i", str(audio_wav),
        "-map", "0:v", "-map", "1:a",
        "-c:v", "copy", "-c:a", "aac", "-shortest", str(out_path),
    ])
    if cp.returncode != 0:
        raise RuntimeError(f"Не удалось склеить клип:\n{cp.stderr[-500:]}")

    return out_path


if __name__ == "__main__":
    out = ROOT / "tests" / "tmp" / "speech_test.mp4"
    print(make_speech_clip(out))
