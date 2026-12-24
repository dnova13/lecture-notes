"""변화 감지: 화면이 바뀐 뒤 멈춘 장면만 고르기."""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from dataclasses import dataclass

import cv2
import numpy as np

Rect = tuple[int, int, int, int]  # x, y, w, h


@dataclass(frozen=True)
class DetectConfig:
    settle: float = 1.5  # 이만큼(초) 멈추면 장면으로 고름
    max_wait: float = 10.0  # 계속 바뀌는 중이면 이만큼(초)마다 한 번 고름
    pixel_diff: int = 30  # 이 밝기 차이(0~255)보다 크면 바뀐 점. 압축 잡음을 거름
    cursor_width: int = 4  # 이 폭(픽셀) 이하의 변화는 커서 깜빡임으로 보고 무시


@dataclass
class Scene:
    started_at: float  # 바뀌기 시작한 때(초)
    captured_at: float  # 화면을 잡은 때(초)
    image: np.ndarray  # BGR


def changed(a: np.ndarray, b: np.ndarray, config: DetectConfig) -> bool:
    """커서보다 넓은 변화가 있는지. a, b는 같은 크기의 흑백 화면."""
    if a is b:
        return False
    if a.shape != b.shape:
        return True
    mask = (cv2.absdiff(a, b) > config.pixel_diff).astype(np.uint8)
    if not mask.any():
        return False
    # 글자 획은 커서처럼 가늘어서, 먼저 가로로 이어 붙인 뒤에 좁은 것을 지운다
    # 가장자리의 변화가 사라지지 않게 둘레에 여백을 둔다
    mask = cv2.copyMakeBorder(mask, 0, 0, 8, 8, cv2.BORDER_CONSTANT, value=0)
    joined = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((1, 7), np.uint8))
    wide = cv2.morphologyEx(joined, cv2.MORPH_OPEN, np.ones((2, config.cursor_width + 1), np.uint8))
    return bool(wide.any())


def select_scenes(
    frames: Iterable[tuple[float, np.ndarray]],
    config: DetectConfig | None = None,
    region: Rect | None = None,
    ignore: Iterable[Rect] = (),
) -> Iterator[Scene]:
    """(시각, 화면)에서 새 내용이 담긴 장면만 고릅니다. 사각형은 모두 원본 화면 기준 픽셀입니다."""
    config = config or DetectConfig()
    ignore = list(ignore)
    source = None  # 직전에 받은 원본 화면
    prev = None  # 직전 화면(흑백)
    picked = None  # 마지막으로 고른 화면(흑백)
    since = None  # 마지막으로 고른 장면과 달라진 때. None이면 새 내용 없음
    moved_at = 0.0  # 마지막으로 움직인 때
    waited_from = 0.0
    now, image, gray = 0.0, None, None

    for now, frame in frames:
        if frame is not source:
            source = frame
            image = _crop(frame, region, ignore)
            gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        if prev is None or changed(prev, gray, config):
            moved_at = now
        prev = gray

        if picked is not None and not changed(picked, gray, config):
            since = None  # 원래 화면으로 돌아왔거나 커서만 깜빡임
            continue
        if since is None:
            since = waited_from = now
        if now - moved_at >= config.settle or now - waited_from >= config.max_wait:
            yield Scene(since, now, image)
            picked, since = gray, None

    if since is not None:
        yield Scene(since, now, image)


def _crop(frame: np.ndarray, region: Rect | None, ignore: list[Rect]) -> np.ndarray:
    """제외 영역을 검게 칠하고 분석 영역만 잘라냅니다."""
    if ignore:
        frame = frame.copy()
        for x, y, w, h in ignore:
            frame[y : y + h, x : x + w] = 0
    if region:
        x, y, w, h = region
        frame = frame[y : y + h, x : x + w]
        if frame.size == 0:
            raise ValueError("분석 영역이 화면 밖에 있습니다.")
    return frame
