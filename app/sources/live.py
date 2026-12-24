"""실시간 입력의 공통 모양. 실제 캡처는 운영체제별 파일(mac.py, windows.py)이 합니다."""

from __future__ import annotations

import sys
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

import numpy as np

SAMPLE_RATE = 16000

OnFrame = Callable[[np.ndarray], None]  # BGR 화면
OnAudio = Callable[[float, np.ndarray], None]  # (첫 소리의 시각, 16kHz 한 채널). 시각은 time.monotonic() 기준
OnError = Callable[[str], None]


class CaptureError(RuntimeError):
    """화면이나 소리를 받을 수 없을 때."""


class PermissionNeeded(CaptureError):
    """운영체제의 화면 기록 권한이 필요할 때."""


@dataclass(frozen=True)
class Target:
    kind: str  # "display" 또는 "window"
    id: int
    name: str
    # 화면 배치에서의 위치와 크기. 창이면 모두 0
    x: float = 0
    y: float = 0
    width: float = 0
    height: float = 0


class LiveSource(Protocol):
    def start(self, on_frame: OnFrame, on_audio: OnAudio, on_error: OnError) -> None: ...

    def stop(self) -> None: ...


def list_targets() -> list[Target]:
    """캡처할 수 있는 화면과 창."""
    return _platform().list_targets()


def open_source(target: Target, region: tuple[float, float, float, float] | None = None) -> LiveSource:
    """region은 화면 왼쪽 위에서 잰 비율(0~1)의 x, y, w, h."""
    return _platform().Source(target, region)


def _platform():
    if sys.platform == "darwin":
        from app.sources import mac

        return mac
    if sys.platform == "win32":
        from app.sources import windows

        return windows
    raise CaptureError("이 운영체제에서는 실시간 입력을 지원하지 않습니다.")


def crop(image: np.ndarray, region: tuple[float, float, float, float] | None) -> np.ndarray:
    if region is None:
        return image
    height, width = image.shape[:2]
    x, y, w, h = region
    left, top = round(x * width), round(y * height)
    return image[top : max(top + 1, round((y + h) * height)), left : max(left + 1, round((x + w) * width))]
