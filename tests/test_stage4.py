"""Консольный тест Этапа 4: размытый фон, нижнее видео, музыка с ducking.

Проверки:
1) compose_frame: кадр 1080x1920, длительность = вырезке (нижнее 6 с
   зациклено на 11.55 с), фон НЕ чёрный (блюр вместо пада этапа 1),
   аудиопоток ровно один (звук нижнего не просочился);
2) субтитры вшиваются поверх готового кадра;
3) mix_audio: музыка зациклена на длину ролика, fade-in на старте;
4) ducking: в окнах с речью музыка тише, чем в контрольном миксе без
   сжатия (ratio=1); в окнах тишины уровни совпадают;
5) mux_audio: итоговый файл со звуком нужной длины.

Запуск:
    .venv\\Scripts\\python.exe tests\\test_stage4.py
"""

from __future__ import annotations

import json
import subprocess as sp
import sys
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402

from config.settings import settings  # noqa: E402
from core import asr, silence  # noqa: E402
from core.analyzer import segments_select  # noqa: E402
from core.audio import mix_audio, mux_audio  # noqa: E402
from core.cutter import cut_segments  # noqa: E402
from core.motion import analyze_motion  # noqa: E402
from core.probe import media_duration, probe  # noqa: E402
from core.subtitles import build_ass, burn_subtitles  # noqa: E402
from core.compositor import compose_frame  # noqa: E402
from core.timeline import map_words  # noqa: E402
from tests.make_speech_clip import make_speech_clip  # noqa: E402
from utils.logging_setup import setup_logging  # noqa: E402

results: list[tuple[str, bool | None, str]] = []


def check(name: str, ok: bool | None, detail: str = "") -> None:
    results.append((name, ok, detail))
    mark = "OK" if ok else ("SKIP" if ok is None else "FAIL")
    print(f"[{mark}] {name}" + (f" — {detail}" if detail else ""))


def rms(path: Path, t0: float, t1: float) -> float:
    """RMS звука в окне [t0, t1] (декодируем наш ffmpeg в float32)."""
    from core.ffmpeg_check import ensure_ffmpeg

    cp = sp.run(
        [ensure_ffmpeg()["ffmpeg"], "-v", "error", "-i", str(path),
         "-ss", f"{t0:.3f}", "-t", f"{t1 - t0:.3f}",
         "-f", "f32le", "-ac", "1", "-ar", "48000", "-"],
        capture_output=True,
    )
    x = np.frombuffer(cp.stdout, dtype=np.float32)
    return float(np.sqrt(np.mean(x ** 2))) if x.size else 0.0


def main() -> int:
    setup_logging(ROOT / "logs")
    print("=== Этап 4: фон, нижнее видео и музыка ===\n")

    # 0. Подготовка: клип с речью -> сегменты -> вырезка -> субтитры.
    clip = ROOT / "tests" / "tmp" / "speech_test.mp4"
    if not clip.exists():
        make_speech_clip(clip)
    info = probe(clip)
    words0 = asr.transcribe(clip, settings)
    sil = silence.detect_silences(clip, settings, duration=info.duration)
    mov = analyze_motion(clip, settings, duration=info.duration)
    segs = segments_select(words0, mov, info.duration, settings)

    cut = cut_segments(clip, segs, ROOT / "output" / "stage4_cut.mp4")
    mapped = map_words(words0, segs)
    ass = build_ass(mapped, ROOT / "output" / "stage4_subs.ass", settings)

    bottom = ROOT / "tests" / "tmp" / "bottom_test.mp4"
    if not bottom.exists():
        from tests.make_test_clips import make_bottom_clip
        make_bottom_clip(bottom)

    # 1. compose_frame: две половины кропом + верх + низ.
    frame = compose_frame(str(cut), str(bottom), str(ROOT / "output" / "stage4_frame.mp4"))
    f_info = probe(frame)
    check("Кадр 1080x1920",
          (f_info.width, f_info.height) == (1080, 1920), str(f_info))
    check("Длительность = вырезке (нижнее зациклено)",
          abs(f_info.duration - probe(cut).duration) < 1.0,
          f"{f_info.duration:.2f} с (нижний ролик всего 6 с)")

    import cv2  # после sys.path-настройки
    cap = cv2.VideoCapture(str(frame))
    cap.set(cv2.CAP_PROP_POS_MSEC, 2000)
    ok, fr = cap.read()
    cap.release()
    corner_filled = False
    if ok:
        corner = fr[0:80, 0:80].mean()
        corner_filled = corner > 60  # у этапа 1 тут был чёрный pad (0-16)
        check("Половины заполнены картинкой, а не чёрным падом", corner_filled,
              f"яркость угла {corner:.0f}")

        # Разделитель по умолчанию выключен: строка у стыка НЕ белая.
        fold = settings.top_split_height()
        row_default = fr[fold - 2:fold + 2, :].mean()
        check("Разделитель выключен по умолчанию", row_default < 200,
              f"яркость у стыка {row_default:.0f}")

    # Разделитель включён: строка у стыка должна стать белой.
    divider_cfg = replace(settings, divider_enabled=True,
                          divider_height=6, divider_color="#FFFFFF")
    frame_div = compose_frame(str(cut), str(bottom),
                              str(ROOT / "output" / "stage4_frame_divider.mp4"),
                              divider_cfg)
    cap = cv2.VideoCapture(str(frame_div))
    cap.set(cv2.CAP_PROP_POS_MSEC, 2000)
    ok, frd = cap.read()
    cap.release()
    row_div = frd[fold - 2:fold + 2, :].mean() if ok else 0.0
    check("Разделитель рисуется белой линией на стыке", row_div > 220,
          f"яркость у стыка {row_div:.0f}")

    # Аудиопоток должен быть один — звук нижнего видео не просочился.
    from core.ffmpeg_check import ensure_ffmpeg
    from utils.run import run_tool
    cp = run_tool([ensure_ffmpeg()["ffprobe"], "-v", "error", "-print_format", "json",
                   "-show_streams", str(frame)])
    n_audio = sum(1 for s in json.loads(cp.stdout).get("streams", [])
                  if s.get("codec_type") == "audio")
    check("Звук нижнего видео отключён (1 аудиопоток)", n_audio == 1, f"потоков: {n_audio}")

    # 2. Субтитры поверх готового кадра.
    burned = burn_subtitles(frame, ass, ROOT / "output" / "stage4_burned.mp4", settings)
    check("Субтитры вшиты в финальный кадр", probe(burned).duration > 0)

    # 3. Музыка: короткий трек (4 с) должен зациклиться на всю длину.
    #    sine в ffmpeg генерируется с амплитудой 1/8 — поднимаем до полной шкалы.
    music = ROOT / "tests" / "tmp" / "music_test.wav"
    if not music.exists():
        from core.ffmpeg_check import ensure_ffmpeg as ef
        run_tool([ef()["ffmpeg"], "-y", "-hide_banner", "-loglevel", "error",
                  "-f", "lavfi", "-i", "sine=frequency=220:duration=4",
                  "-af", "volume=8.0", str(music)])
    cut_dur = media_duration(cut)
    mix = mix_audio(burned, music, ROOT / "output" / "stage4_mix.m4a", settings,
                    duration=cut_dur)
    m_dur = media_duration(mix)
    check("Микс длительностью ролика", abs(m_dur - cut_dur) < 0.5,
          f"{m_dur:.2f} с vs {cut_dur:.2f} с")

    # 4. Ducking: сравниваем с контрольным миксом ratio=1 (без сжатия).
    noduck_cfg = replace(settings, ducking_ratio=1.0)
    mix_noduck = mix_audio(burned, music, ROOT / "output" / "stage4_mix_noduck.m4a",
                           noduck_cfg, duration=cut_dur)

    speech_win = (1.3, 3.2)   # внутри первой фразы
    quiet_win = (5.5, 7.5)    # внутри детектированной паузы
    d_sp = rms(mix, *speech_win)
    nd_sp = rms(mix_noduck, *speech_win)
    d_q = rms(mix, *quiet_win)
    nd_q = rms(mix_noduck, *quiet_win)
    check("Музыка тише под речью (ducking работает)",
          nd_sp - d_sp > 0.02,
          f"речь: {nd_sp:.3f} -> {d_sp:.3f}")
    check("В тишине музыка не зажата",
          abs(nd_q - d_q) < 0.03,
          f"тишина: {nd_q:.3f} vs {d_q:.3f}")

    fade_start = rms(mix, 0.05, 0.30)   # fade-in 1.0 с ещё активен, речи нет
    fade_end_ref = rms(mix, 1.8, 2.8)
    check("Fade-in музыки на старте", fade_start < 0.7 * fade_end_ref,
          f"{fade_start:.3f} vs {fade_end_ref:.3f}")

    # 5. Сборка: подмена звука без перекодирования.
    final = mux_audio(burned, mix, ROOT / "output" / "stage4_final.mp4")
    f_final = probe(final)
    check("Итог собран (видео+микс, без перекодирования)",
          f_final.has_audio and abs(f_final.duration - cut_dur) < 0.6, str(f_final))

    # Превью из итогового файла в момент первого слова (видны субтитры).
    if mapped:
        cap = cv2.VideoCapture(str(final))
        cap.set(cv2.CAP_PROP_POS_MSEC, (mapped[0].start + 0.3) * 1000)
        ok, fr = cap.read()
        cap.release()
        if ok:
            cv2.imwrite(str(ROOT / "output" / "stage4_preview.png"), fr)

    print("\nПревью: output/stage4_preview.png")

    failed = [n for n, ok, _ in results if ok is False]
    print(f"\nПройдено проверок: {len(results) - len(failed)}/{len(results)}"
          + (f"  ПРОВАЛЕНО: {failed}" if failed else ""))
    print("Этап 4 пройден." if not failed else "Этап 4: есть провалы — см. лог.")
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
