"""Детекция «мёртвых» кадров через OpenCV (разница соседних кадров).

Кадры берутся с пониженной частотой (motion_sample_fps) и в уменьшенном
размере — этого достаточно, чтобы отличить статичную «застывшую» камеру
от живой картинки, а анализ проходит в разы быстрее полного декодирования.
"""

from __future__ import annotations

import logging
from pathlib import Path

from config.settings import Settings, settings

log = logging.getLogger(__name__)

_ANALYSIS_WIDTH = 160  # ширина уменьшенного кадра для сравнения


def analyze_motion(
    video_path: str | Path,
    cfg: Settings = settings,
    duration: float | None = None,
) -> list[tuple[float, float]]:
    """Вернуть участки с движением: [(start, end)].

    «Движение» = средняя абсолютная разность соседних кадров выше
    motion_threshold. Границы — с точностью до шага выборки.
    """
    import cv2
    import numpy as np

    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        raise RuntimeError(f"OpenCV не смог открыть файл: {video_path}")

    src_fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    step = max(1, round(src_fps / cfg.motion_sample_fps))
    sample_dt = step / src_fps  # сколько секунд между анализируемыми кадрами

    prev_gray = None
    samples: list[tuple[float, float]] = []  # (время, оценка движения)
    idx = 0
    try:
        while True:
            if not cap.grab():
                break
            if idx % step == 0:
                ok, frame = cap.retrieve()
                if not ok:
                    break
                h, w = frame.shape[:2]
                scale = _ANALYSIS_WIDTH / w
                small = cv2.resize(frame, (_ANALYSIS_WIDTH, max(1, round(h * scale))))
                gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
                if prev_gray is not None:
                    diff = cv2.absdiff(gray, prev_gray)
                    samples.append((idx / src_fps, float(np.mean(diff))))
                else:
                    samples.append((idx / src_fps, 0.0))
                prev_gray = gray
            idx += 1
    finally:
        cap.release()

    if not samples:
        return []

    # Первый сэмпл сравнивать не с чем (score=0) — не считаем его «тишиной».
    scores = [s[1] for s in samples]
    times = [s[0] for s in samples]

    # Медианное сглаживание по окну 3 — гасит одиночные вспышки (вспышка камеры и т.п.).
    smoothed = np.copy(np.array(scores))
    for i in range(1, len(scores) - 1):
        smoothed[i] = np.median(scores[i - 1 : i + 2])

    active = smoothed > cfg.motion_threshold

    # Сборка интервалов из подряд идущих активных сэмплов.
    intervals: list[list[float]] = []
    start_t: float | None = None
    for i, flag in enumerate(active):
        if flag and start_t is None:
            start_t = times[i]
        elif not flag and start_t is not None:
            intervals.append([start_t, times[i]])
            start_t = None
    if start_t is not None:
        end_t = times[-1] + (duration - times[-1] if duration else sample_dt)
        intervals.append([start_t, float(end_t)])

    # Склейка мелких промежутков, чтобы движение не мигало.
    merged: list[list[float]] = []
    for iv in intervals:
        if merged and iv[0] - merged[-1][1] < cfg.motion_merge_gap:
            merged[-1][1] = iv[1]
        else:
            merged.append(list(iv))

    result = [(max(0.0, a), b) for a, b in merged]
    log.info("Активных участков с движением: %d", len(result))
    return result
