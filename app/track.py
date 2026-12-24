"""코드 합치기: 장면마다 다시 읽힌 영역을 하나의 문서로 잇기.

LLM을 쓰지 않고 줄끼리 비교합니다. 같은 줄을 여러 번 읽은 결과를 모아 OCR 오류도 줄입니다.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from difflib import SequenceMatcher

from app.layout import Block, Line

SAME_LINE = 0.8  # 이만큼 비슷하면 같은 줄을 고친 것으로 봄
SAME_DOCUMENT = 0.5  # 두 영역 중 짧은 쪽의 줄이 이만큼 겹치면 같은 문서
CONFUSED = str.maketrans({"I": "l", "1": "l", "|": "l", "i": "l", "O": "0", "o": "0", ",": ".", "`": "'"})


def key(text: str) -> str:
    """OCR이 자주 헷갈리는 차이를 없앤 비교용 글자. 기록에는 쓰지 않습니다."""
    return re.sub(r"[\s√✓②①_]+", "", text).translate(CONFUSED)


@dataclass
class TrackedLine:
    readings: Counter = field(default_factory=Counter)  # 읽은 글자마다 확신도를 더한 값

    @classmethod
    def read(cls, text: str, score: float) -> TrackedLine:
        line = cls()
        line.add(text, score)
        return line

    def add(self, text: str, score: float) -> None:
        self.readings[text] += score

    @property
    def text(self) -> str:
        return max(self.readings, key=self.readings.get)

    @property
    def key(self) -> str:
        return key(self.text)

    @property
    def doubtful(self) -> bool:
        """읽을 때마다 글자가 달랐고 한쪽이 뚜렷하게 많지 않은 줄. 띄어쓰기 차이는 빼고 봅니다."""
        votes: Counter = Counter()
        for text, score in self.readings.items():
            votes["".join(text.split())] += score
        top = [count for _, count in votes.most_common(2)]
        return len(top) == 2 and top[1] > top[0] / 2


@dataclass
class Document:
    lines: list[TrackedLine]
    code: bool

    @property
    def text(self) -> str:
        return "\n".join(line.text for line in self.lines)

    @property
    def doubtful(self) -> list[str]:
        return [line.text.strip() for line in self.lines if line.doubtful]


@dataclass
class Change:
    """한 장면에서 문서에 생긴 변화."""

    document: Document
    added: list[str]  # 새로 나오거나 고쳐진 줄
    snapshot: str  # 이 장면까지의 문서 전체


class Tracker:
    def __init__(self) -> None:
        self.documents: list[Document] = []

    def add(self, blocks: list[Block]) -> list[Change]:
        """한 장면의 영역들을 넣고, 새 내용이 생긴 문서만 돌려줍니다."""
        changes = []
        used: set[int] = set()
        for block in blocks:
            document = self._find(block, used)
            if document is None:
                document = Document([TrackedLine.read(x.text, x.score) for x in block.lines], block.code)
                self.documents.append(document)
                added = [line.text for line in block.lines]
            else:
                added = _update(document, block)
            used.add(id(document))
            if added:
                changes.append(Change(document, added, document.text))
        return changes

    def _find(self, block: Block, used: set[int]) -> Document | None:
        keys = [k for line in block.lines if len(k := key(line.text)) >= 2]
        best, best_score = None, 0.0
        for document in reversed(self.documents):  # 점수가 같으면 최근 문서
            if id(document) in used:
                continue
            others = [k for line in document.lines if len(k := line.key) >= 2]
            if not keys or not others:
                continue
            short, long = sorted((keys, others), key=len)
            score = sum(any(_similar(a, b) for b in long) for a in short) / len(short)
            if score >= SAME_DOCUMENT and score > best_score:
                best, best_score = document, score
        return best


def _similar(a: str, b: str) -> bool:
    if a == b:
        return True
    short, long = sorted((a, b), key=len)
    if len(short) >= 4 and long.startswith(short):
        return True  # 쓰다 만 줄
    if len(short) / len(long) < SAME_LINE * 0.75:
        return False
    matcher = SequenceMatcher(None, a, b, autojunk=False)
    return matcher.quick_ratio() >= SAME_LINE and matcher.ratio() >= SAME_LINE


def _align(document: Document, block: Block) -> list[Line]:
    """들여쓰기는 보이는 줄 중 맨 왼쪽부터 잰 값이라, 스크롤하면 기준이 달라집니다. 같은 줄을 찾아 맞춥니다."""
    indents: dict[str, list[int]] = {}
    for line in document.lines:
        indents.setdefault(line.key, []).append(_indent(line.text))
    gaps = Counter(indents[k][0] - _indent(line.text) for line in block.lines
                   if len(k := key(line.text)) >= 3 and len(indents.get(k, [])) == 1)
    if not gaps:
        return block.lines
    gap = max(gaps, key=lambda g: (gaps[g], -abs(g)))
    if gap < 0:  # 새 화면에 더 왼쪽의 줄이 있으므로 문서를 민다
        for line in document.lines:
            line.readings = Counter({" " * -gap + text: score for text, score in line.readings.items()})
        return block.lines
    return [Line(" " * gap + line.text, line.score) for line in block.lines]


def _indent(text: str) -> int:
    return len(text) - len(text.lstrip(" "))


def _update(document: Document, block: Block) -> list[str]:
    """새로 읽은 영역을 문서에 합칩니다. 문서의 줄을 바꾸고 새 내용이 담긴 줄을 돌려줍니다."""
    old, new = document.lines, _align(document, block)
    old_keys, new_keys = [line.key for line in old], [key(line.text) for line in new]
    result: list[TrackedLine] = []
    added: list[str] = []
    matcher = SequenceMatcher(None, old_keys, new_keys, autojunk=False)
    for tag, i0, i1, j0, j1 in matcher.get_opcodes():
        if tag == "equal":
            for line, seen in zip(old[i0:i1], new[j0:j1]):
                line.add(seen.text, seen.score)
                result.append(line)
            continue
        # 맨 위나 맨 아래에서만 사라진 줄은 지운 것이 아니라 스크롤로 가려진 것으로 본다
        hidden = tag == "delete" and (i0 == 0 or i1 == len(old))
        if hidden:
            result += old[i0:i1]
            continue
        rest = list(range(i0, i1))
        for j in range(j0, j1):
            match = next((i for i in rest if _similar(old_keys[i], new_keys[j])), None)
            seen = new[j]
            line = TrackedLine.read(seen.text, seen.score)
            if match is not None:
                # 앞서 지나친 줄은 이 자리에서 사라졌거나, 끝에 걸쳐 있으면 가려진 줄
                skipped = [i for i in rest if i < match]
                if i0 == 0 and j == j0:
                    result += [old[i] for i in skipped]
                rest = [i for i in rest if i > match]
            result.append(line)
            # 코드가 아닌 화면에서는 비슷한 줄을 같은 줄을 다르게 읽은 것으로 보고 다시 보여주지 않는다
            if len(new_keys[j]) >= 3 and (match is None or document.code):
                added.append(seen.text)
        if i1 == len(old) and i0 != i1 and rest and j1 == len(new) and len(rest) < i1 - i0:
            result += [old[i] for i in rest]
    document.lines = result
    document.code = document.code or block.code
    return added
