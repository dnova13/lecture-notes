"""글자 추출: 화면에서 글자 상자를 읽기. 줄과 영역으로 묶는 일은 layout.py가 합니다."""

from __future__ import annotations

import numpy as np
from local_ocr import OcrConfig, recognize

from app.layout import Box


def read_boxes(image: np.ndarray, config: OcrConfig | None = None, min_score: float = 0.5) -> list[Box]:
    """BGR 화면에서 글자 상자를 읽습니다."""
    return [Box(t.text, t.score, t.x0, t.y0, t.x1, t.y1) for t in recognize(image[:, :, ::-1], config, min_score)]
