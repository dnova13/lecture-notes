"""화면 정리: 글자 상자를 영역(단, 창)으로 나누고 줄과 들여쓰기를 되살리기."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from statistics import median

GUTTER = 3.0  # 글자 높이의 이 배수보다 넓게 빈 세로 띠가 있으면 다른 단
SLAB_GAP = 0.9  # 글자 높이의 이 배수보다 넓게 빈 가로 띠에서 위아래를 나눠 봄
FAR_GAP = 4.0  # 이보다 멀리 떨어진 위아래는 다른 영역
ADDRESS = re.compile(r"(https?://)?([\w-]+\.)+[a-z]{2,}(/\S*)?", re.IGNORECASE)
CODE = re.compile(
    r"[;{}]\s*$|\w\(.*\)\s*:?\s*$|\]\s*$|^\s*[@#}\])]|=>|->|::|==|!=|\w\s*[-+*/]?=\s*\S|\w\(.*\)|</?\w+|/>"
    r"|^\s*(def|class|import|from|return|if|elif|else|for|while|try|except|with|func|fn|let|const|var|public"
    r"|private|static|void|int|function|export|package|struct|impl|SELECT|INSERT)\b"
)
ICON = re.compile(r"[^\w(){}\[\];]?")
HANGUL = re.compile("[가-힣]")
QUOTED = re.compile(r"""(["']).*?\1|(#|//|--|/\*).*$""")  # 문자열과 주석에는 한글이 올 수 있음


@dataclass
class Box:
    text: str
    score: float  # 확신도 0~1
    x0: float
    y0: float
    x1: float
    y1: float

    @property
    def h(self) -> float:
        return self.y1 - self.y0

    @property
    def cy(self) -> float:
        return (self.y0 + self.y1) / 2


@dataclass
class Line:
    text: str  # 들여쓰기 포함
    score: float  # 줄 안에서 가장 낮은 확신도


@dataclass
class Block:
    lines: list[Line]
    code: bool

    @property
    def text(self) -> str:
        return "\n".join(line.text for line in self.lines)


def layout(boxes: list[Box], height: int = 0) -> list[Block]:
    """글자 상자를 읽는 순서의 영역 목록으로 바꿉니다. height는 화면 높이(픽셀)."""
    boxes = [b for b in boxes if b.h > 0 and b.x1 > b.x0 and b.text.strip()]
    if height:
        boxes = _drop_browser_bar(boxes, height)
    return [block for group in _split(boxes) for block in _blocks(group)]


def _drop_browser_bar(boxes: list[Box], height: int) -> list[Box]:
    """화면 맨 위의 탭과 주소창을 뺍니다. 제목이 주소인 슬라이드는 글자가 커서 남습니다."""
    for bar in boxes:
        if (bar.cy < height * 0.12 and bar.h < height * 0.025 and ADDRESS.fullmatch(bar.text.strip())
                and any(b.y1 < bar.cy for b in boxes)):
            return [b for b in boxes if b.cy > bar.y1]
    return boxes


def _split(boxes: list[Box]) -> list[list[Box]]:
    if len(boxes) < 2:
        return [boxes] if boxes else []
    unit = median(b.h for b in boxes)
    slabs = _cut([(b.y0, b.y1, b) for b in boxes], unit * SLAB_GAP)
    groups = [slabs[0]]
    for slab in slabs[1:]:
        both = groups[-1] + slab
        gap = min(b.y0 for b in slab) - max(b.y1 for b in groups[-1])
        most = max(len(_columns(groups[-1], unit)), len(_columns(slab, unit)))
        menu = _is_menu(groups[-1], unit) or _is_menu(slab, unit)
        if not menu and gap <= unit * FAR_GAP and len(_columns(both, unit)) >= most:
            groups[-1] = both
        else:
            groups.append(slab)
    out = []
    for group in groups:
        columns = _columns(group, unit)
        if len(groups) == 1 and len(columns) == 1:
            out.append(group)
        else:
            for column in columns:
                out += _split(column) if len(column) < len(boxes) else [column]
    return out


def _columns(boxes: list[Box], unit: float) -> list[list[Box]]:
    """세로로 길게 빈 띠에서 단을 나눕니다. 메뉴처럼 한 줄뿐인 것은 나누지 않습니다."""
    if len(_rows(boxes)) < 2:
        return [boxes]
    return _cut([(b.x0, b.x1, b) for b in boxes], unit * GUTTER)


def _is_menu(boxes: list[Box], unit: float) -> bool:
    """넓은 간격으로 셋 이상 늘어선 한 줄. 아래 내용의 단과 우연히 맞아도 붙이지 않습니다."""
    return len(_rows(boxes)) == 1 and len(_cut([(b.x0, b.x1, b) for b in boxes], unit * GUTTER)) >= 3


def _cut(spans: list[tuple[float, float, Box]], gap: float) -> list[list[Box]]:
    """한 방향으로 늘어놓고 gap보다 넓게 빈 곳에서 자릅니다."""
    spans.sort(key=lambda s: s[0])
    groups, end = [[spans[0][2]]], spans[0][1]
    for start, stop, box in spans[1:]:
        if start - end > gap:
            groups.append([])
        groups[-1].append(box)
        end = max(end, stop)
    return groups


def _rows(boxes: list[Box]) -> list[list[Box]]:
    """세로로 겹치는 상자를 한 줄로 묶습니다."""
    rows: list[list[Box]] = []
    for box in sorted(boxes, key=lambda b: b.cy):
        row = rows[-1] if rows else None
        if row and abs(median(b.cy for b in row) - box.cy) < min(box.h, median(b.h for b in row)) / 2:
            row.append(box)
        else:
            rows.append([box])
    for row in rows:
        row.sort(key=lambda b: b.x0)
    return rows


def _blocks(boxes: list[Box]) -> list[Block]:
    """줄 번호가 있는 구간은 편집기 화면이므로 위아래의 다른 글자와 나눕니다."""
    rows = _rows(boxes)
    editor = _editor_rows(rows)
    if editor is None:
        parts = [(rows, False)]
    else:
        first, last, edge = editor
        code = [kept for row in rows[first:last] if (kept := [b for b in row if b.x1 > edge])]
        # 편집기 줄만 놓고 보면 옆 창과의 빈 띠가 드러난다. 맨 왼쪽이 코드다
        inside = [b for row in code for b in row]
        columns = _columns(inside, median(b.h for b in inside))
        parts = [(rows[:first], False), (_rows(columns[0]), True)]
        parts += [(_rows(column), False) for column in columns[1:]] + [(rows[last:], False)]
    return [block for part, numbered in parts if (block := _block(part, numbered))]


def _editor_rows(rows: list[list[Box]]) -> tuple[int, int, float] | None:
    """점점 커지는 줄 번호가 셋 이상 이어지는 구간의 (첫 줄, 끝 줄, 줄 번호 칸의 오른쪽 끝)."""
    numbers = [(i, row[0]) for i, row in enumerate(rows) if row[0].text.strip().isdigit() and len(row[0].text) <= 5]
    best: list[tuple[int, Box]] = []
    run: list[tuple[int, Box]] = []
    for i, box in numbers:
        fits = run and 0 < int(box.text) - int(run[-1][1].text) <= 5 and abs(box.x1 - run[-1][1].x1) < box.h
        run = run + [(i, box)] if fits else [(i, box)]
        best = max(best, run, key=len)
    if len(best) < 3:
        return None
    first, last = best[0][0], best[-1][0] + 1
    edge = max(b.x1 for _, b in best)
    if not any(b.x1 > edge for row in rows[first:last] for b in row):
        return None  # 숫자뿐인 표의 한 칸
    unit = median(b.h for _, b in best)
    # 숫자를 글자로 잘못 읽은 줄 번호(80 → B0)까지 빼려고 칸의 오른쪽 끝을 조금 넉넉히 본다
    return first, last, edge + unit * 0.3


def _block(rows: list[list[Box]], numbered: bool) -> Block | None:
    # 아이콘을 글자로 읽은 기호 하나짜리 줄은 들여쓰기의 기준까지 흔든다. 괄호만 있는 줄은 코드다
    rows = [row for row in rows if not ICON.fullmatch("".join(b.text for b in row).strip())]
    boxes = [b for row in rows for b in row]
    if sum(len(b.text.strip()) for b in boxes) < 2:
        return None
    left = min(b.x0 for b in boxes)
    char_w = median((b.x1 - b.x0) / _width(b.text.strip()) for b in boxes)
    lines = []
    for row in rows:
        text = " " * round((row[0].x0 - left) / char_w) + row[0].text.strip()
        for a, b in zip(row, row[1:]):
            text += " " * min(4, max(1, round((b.x0 - a.x1) / char_w))) + b.text.strip()
        lines.append(Line(text, min(b.score for b in row)))
    return Block(lines, numbered or is_code([line.text for line in lines]))


def is_code(lines: list[str]) -> bool:
    """줄의 절반 이상이 코드처럼 보이는지. 설명이나 메뉴의 한글은 코드로 보지 않습니다."""
    lines = [line for line in lines if line.strip()]
    hits = sum(bool(CODE.search(line)) and not HANGUL.search(QUOTED.sub("", line)) for line in lines)
    return hits >= min(2, len(lines)) and hits >= len(lines) * 0.5 and hits > 0


def _width(text: str) -> int:
    """글자가 차지하는 칸 수. 한글은 두 칸입니다."""
    return sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in text)
