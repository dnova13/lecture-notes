"""노트: 저장된 기록을 읽어 시간별 기록과 마크다운 노트로 만들기."""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.layout import layout
from app.merge import Chapter, Section, make_chapters, make_sections
from app.store import Store
from app.track import Document, Tracker, key

SCREEN_LINES = 12  # 노트에 넣는 코드가 아닌 화면 글자의 최대 줄 수


@dataclass
class Notes:
    title: str
    finished: bool
    sections: list[Section]
    chapters: list[Chapter]
    summary: dict | None


def load(store: Store, lecture_id: int) -> Notes | None:
    lecture = store.lecture(lecture_id)
    if lecture is None:
        return None
    tracker = Tracker()
    scenes = [(start, end, tracker.add(layout(boxes, height)))
              for start, end, boxes, height in store.scenes(lecture_id)]
    speeches = store.speeches(lecture_id)
    sections = make_sections(scenes, speeches)
    chapters = make_chapters(sections, speeches)
    summary = store.summary(lecture_id)
    if summary and len(summary["chapters"]) != len(chapters):
        summary = None  # 요약한 뒤 챕터가 달라졌으면 다시 요약해야 한다
    return Notes(lecture["title"], bool(lecture["finished_at"]), sections, chapters, summary)


def clock(seconds: float) -> str:
    total = int(seconds)
    return f"{total // 3600:02d}:{total // 60 % 60:02d}:{total % 60:02d}"


def timeline(notes: Notes) -> str:
    """시간별 기록. 화면은 새로 나온 줄만 보여줍니다."""
    out = []
    for section in notes.sections:
        out.append(f"[{clock(section.start)} ~ {clock(section.end)}]")
        if section.screen:
            out.append(f"<화면>\n{section.screen}")
        if section.speech:
            out.append("<설명>\n" + "\n".join(section.speech))
        out.append("")
    return "\n".join(out).rstrip()


def markdown(notes: Notes) -> str:
    out = [f"# {_plain(notes.title)}", ""]
    if not notes.finished:
        out += ["> 처리가 중간에 멈춘 강의입니다.", ""]
    if notes.summary:
        out += ["## 전체 요약", "", *_bullets(notes.summary["overall"]), ""]
    for number, chapter in enumerate(notes.chapters, 1):
        info = notes.summary["chapters"][number - 1] if notes.summary else None
        title = f" {_plain(info['title'])}" if info else ""
        out += [f"## {number}.{title} ({clock(chapter.start)} ~ {clock(chapter.end)})", ""]
        if info:
            out += [*_bullets(info["points"]), ""]
        for document, text in _whole(chapter.documents):
            if document.code:
                out += ["**코드**", "", _fence(text), ""]
                doubtful = [line for line in document.doubtful if line in text]
                if doubtful:
                    out += ["글자를 확인해야 하는 줄:", "", _fence("\n".join(doubtful)), ""]
        screen = [line.strip() for document, text in chapter.documents if not document.code
                  for line in text.split("\n") if line.strip()]
        if screen:
            shown = screen[:SCREEN_LINES]
            if len(screen) > len(shown):
                shown.append(f"... 외 {len(screen) - len(shown)}줄")
            out += ["**화면 글자**", "", _fence("\n".join(shown)), ""]
        if chapter.speech and not info:
            out += ["**설명 (받아쓴 글)**", "", _plain(" ".join(chapter.speech)), ""]
    return "\n".join(out).rstrip() + "\n"


def _whole(documents: list[tuple[Document, str]]) -> list[tuple[Document, str]]:
    """창이나 메뉴에 가려 일부만 읽힌 코드를 뺍니다. 대부분의 줄이 더 긴 코드에 있으면 그 조각으로 봅니다."""
    keys = [{k for line in text.split("\n") if len(k := key(line)) >= 3} for _, text in documents]
    kept = []
    for i, item in enumerate(documents):
        part = item[0].code and keys[i] and any(
            documents[j][0].code and (len(keys[j]), -j) > (len(keys[i]), -i)
            and len(keys[i] & keys[j]) >= len(keys[i]) * 0.7
            for j in range(len(documents)) if j != i)
        if not part:
            kept.append(item)
    return kept


def _plain(text: str) -> str:
    """받아쓴 글이나 모델이 만든 글이 마크다운 문법으로 읽히지 않게 합니다."""
    return re.sub(r"([\\`*_\[\]<>#|~])", r"\\\1", " ".join(text.split()))


def _bullets(points: list[str]) -> list[str]:
    return [f"- {_plain(point)}" for point in points]


def _fence(text: str) -> str:
    longest = max((len(run) for run in re.findall(r"`+", text)), default=0)
    fence = "`" * max(3, longest + 1)
    return f"{fence}\n{text}\n{fence}"
