"""시험용 강의 화면 그리기. 타이핑, 커서 깜빡임, 슬라이드 전환을 흉내 냅니다."""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

SIZE = (1920, 1080)
CODE = '''def squares(numbers):
    result = []
    for n in numbers:
        if n % 2 == 0:
            result.append(n ** 2)
    return result

print(squares(range(10)))'''


def _font(size: int):
    for path in ("/System/Library/Fonts/Menlo.ttc", "C:/Windows/Fonts/consola.ttf",
                 "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"):
        if Path(path).exists():
            return ImageFont.truetype(path, size)
    return ImageFont.load_default(size)


def code_screen(text: str, cursor: bool = False, size: int = 28) -> np.ndarray:
    """어두운 편집기 화면(BGR)."""
    image = Image.new("RGB", SIZE, (30, 30, 30))
    draw = ImageDraw.Draw(image)
    font = _font(size)
    step = int(size * 1.5)
    lines = text.split("\n")
    for i, line in enumerate(lines):
        draw.text((120, 100 + i * step), line, font=font, fill=(212, 212, 212))
    if cursor:
        x = 120 + draw.textlength(lines[-1], font=font)
        y = 100 + (len(lines) - 1) * step
        draw.rectangle((x + 1, y, x + 2, y + size), fill=(230, 230, 230))
    return np.array(image)[:, :, ::-1].copy()


def slide(title: str) -> np.ndarray:
    image = Image.new("RGB", SIZE, (250, 250, 250))
    ImageDraw.Draw(image).text((200, 300), title, font=_font(80), fill=(20, 20, 20))
    return np.array(image)[:, :, ::-1].copy()


def lecture(step: float = 0.25):
    """슬라이드 5초 → 코드 타이핑(초당 8글자) → 커서만 깜빡이며 10초 → 슬라이드 5초."""
    frames = [slide("List and Loop")] * int(5 / step)
    count = int(len(CODE) / 8 / step) + 1
    frames += [code_screen(CODE[: int(i * step * 8)], cursor=True) for i in range(1, count + 1)]
    on, off = code_screen(CODE, True), code_screen(CODE, False)
    frames += [on if i // 2 % 2 else off for i in range(int(10 / step))]
    frames += [slide("Summary")] * int(5 / step)
    return [(i * step, frame) for i, frame in enumerate(frames)]


def write_video(path: Path, frames, step: float = 0.25) -> None:
    out = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 1 / step, SIZE)
    assert out.isOpened()
    for _, frame in frames:
        out.write(frame)
    out.release()


if __name__ == "__main__":
    import sys

    write_video(Path(sys.argv[1]), lecture())
