"""시간 맞추기: 화면에 새로 나온 내용과 설명을 구간으로, 구간을 챕터로 묶기."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from app.track import Change, Document

CHAPTER_MIN = 180.0  # 이보다 짧은 챕터는 만들지 않음(초)
CHAPTER_MAX = 420.0  # 화면이 그대로여도 이만큼마다 나눔(초)


@dataclass
class Section:
    start: float
    end: float
    changes: list[Change] = field(default_factory=list)
    speech: list[str] = field(default_factory=list)

    @property
    def screen(self) -> str:
        """이 구간에서 새로 나온 줄만. 영역 사이에는 빈 줄을 둡니다."""
        return "\n\n".join("\n".join(change.added) for change in self.changes)


@dataclass
class Chapter:
    start: float
    end: float
    documents: list[tuple[Document, str]]  # 이 챕터에서 바뀐 문서와 챕터가 끝날 때의 내용
    speech: list[str]


def make_sections(scenes: Sequence[tuple[float, float, list[Change]]], speeches: Sequence[Mapping]) -> list[Section]:
    """장면은 (바뀐 때, 화면을 잡은 때, 새 내용). 새 내용이 없는 장면은 앞 구간에 이어 붙입니다.

    두 구간에 걸친 말은 가운데 시각이 속한 구간에 넣습니다. 입력은 모두 시간순이어야 합니다.
    """
    sections = [Section(start, end, changes) for start, end, changes in scenes if changes]
    if speeches and (not sections or _middle(speeches[0]) < sections[0].start):
        sections.insert(0, Section(min(0.0, speeches[0]["start"]), speeches[0]["end"]))
    for section, following in zip(sections, sections[1:]):
        section.end = following.start
    current = 0
    for speech in speeches:
        while current + 1 < len(sections) and _middle(speech) >= sections[current + 1].start:
            current += 1
        sections[current].speech.append(speech["text"])
    if sections:
        last = [end for _, end, _ in scenes[-1:]] + [s["end"] for s in speeches[-1:]]
        sections[-1].end = max(sections[-1].end, *last)
    return sections


def make_chapters(sections: Sequence[Section], speeches: Sequence[Mapping]) -> list[Chapter]:
    """화면이 새 내용으로 바뀌는 곳에서 챕터를 나눕니다. 화면이 그대로면 말이 시작되는 곳에서 나눕니다."""
    if not sections:
        return []
    events = [(s.start, any(c.snapshot == "\n".join(c.added) for c in s.changes)) for s in sections]
    events += [(s["start"], False) for s in speeches]
    end = sections[-1].end
    bounds = [sections[0].start]
    for time, new_screen in sorted(events):
        length = time - bounds[-1]
        if length >= CHAPTER_MAX or (new_screen and length >= CHAPTER_MIN):
            bounds.append(time)
    if len(bounds) > 1 and end - bounds[-1] < CHAPTER_MIN / 3:
        bounds.pop()  # 끝에 남은 자투리는 앞 챕터에 붙인다
    chapters = []
    for start, stop in zip(bounds, bounds[1:] + [float("inf")]):
        documents: dict[int, tuple[Document, str]] = {}
        for section in sections:
            if start <= section.start < stop:
                for change in section.changes:
                    documents[id(change.document)] = (change.document, change.snapshot)
        first = start if start > bounds[0] else float("-inf")
        speech = [s["text"] for s in speeches if first <= _middle(s) < stop]
        chapters.append(Chapter(start, min(stop, end), list(documents.values()), speech))
    return chapters


def _middle(speech: Mapping) -> float:
    return (speech["start"] + speech["end"]) / 2
