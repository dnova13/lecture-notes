"""동영상 파일 입력."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import cv2
import numpy as np


class VideoOpenError(ValueError):
    """동영상을 열 수 없을 때."""


def read_frames(path: str | Path, interval: float = 0.5) -> Iterator[tuple[float, np.ndarray]]:
    """interval초마다 (시각, BGR 화면)을 내보냅니다.

    화면 녹화 파일은 화면이 멈춘 동안 프레임이 없을 수 있습니다. 그래서 프레임 수를 세지 않고
    시각을 기준으로 읽고, 빈 시간에는 직전 화면을 다시 내보냅니다.
    """
    cap = cv2.VideoCapture(str(path))
    try:
        if not cap.isOpened():
            raise VideoOpenError(f"동영상을 열 수 없습니다: {path}")
        start = None
        last = None
        tick = 0
        while cap.grab():
            pts = cap.get(cv2.CAP_PROP_POS_MSEC) / 1000
            if start is None:
                start = pts
            now = pts - start
            while last is not None and tick * interval < now - 1e-6:
                yield tick * interval, last
                tick += 1
            ok, frame = cap.retrieve()
            if ok:
                last = frame
        if last is None:
            raise VideoOpenError(f"읽을 수 있는 화면이 없습니다: {path}")
        yield tick * interval, last
    finally:
        cap.release()


def duration(path: str | Path) -> float:
    """영상 길이(초). 알 수 없으면 0."""
    cap = cv2.VideoCapture(str(path))
    try:
        fps = cap.get(cv2.CAP_PROP_FPS)
        return cap.get(cv2.CAP_PROP_FRAME_COUNT) / fps if fps > 0 else 0.0
    finally:
        cap.release()
