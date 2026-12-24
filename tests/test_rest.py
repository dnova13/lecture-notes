import json

import pytest

from app import notes
from app.layout import Box
from app.sources.file import VideoOpenError, duration, read_frames
from app.store import Store
from app.stt import Speech
from app.track import Document
from tests.synth import lecture, write_video


def boxes_of(text):
    return [Box(t.strip(), 0.9, 100 + (len(t) - len(t.lstrip())) * 10, i * 30,
                100 + len(t) * 10, i * 30 + 20) for i, t in enumerate(text.split("\n"))]


@pytest.fixture
def store():
    with Store(":memory:") as store:
        yield store


def test_notes_show_only_new_lines_and_final_code(store):
    lecture_id = store.add_lecture("파이썬 *기초*")
    assert store.add_scene(lecture_id, 0, 2, boxes_of("def f(x):\n    y = x"), 0)
    assert store.add_scene(lecture_id, 10, 12, boxes_of("def f(x):\n    y = x"), 0)
    assert store.add_scene(lecture_id, 20, 22, boxes_of("def f(x):\n    y = x\n    return y"), 0)
    assert not store.add_scene(lecture_id, 30, 31, [], 0)
    store.add_speeches(lecture_id, [Speech(1, 3, "함수를 만듭니다."), Speech(11, 13, "아직 같은 화면입니다."),
                                    Speech(21, 23, "값을 돌려줍니다.")])
    store.finish_lecture(lecture_id)
    found = notes.load(store, lecture_id)
    assert [(s.start, s.end, s.screen, s.speech) for s in found.sections] == [
        (0, 20, "def f(x):\n    y = x", ["함수를 만듭니다.", "아직 같은 화면입니다."]),
        (20, 23, "    return y", ["값을 돌려줍니다."]),
    ]
    text = notes.markdown(found)
    assert "```\ndef f(x):\n    y = x\n    return y\n```" in text
    assert text.startswith("# 파이썬 \\*기초\\*\n")
    assert text.count("def f(x)") == 1


def test_partly_hidden_code_is_not_repeated(store):
    lecture_id = store.add_lecture("강의")
    lines = ["import os", "def load(path):", "    return open(path)", "def save(path):", "    pass"]
    store.add_scene(lecture_id, 0, 1, boxes_of("\n".join(lines)), 0)
    store.add_scene(lecture_id, 5, 6, boxes_of("total = compute(items)\nshow(total)"), 0)
    found = notes.load(store, lecture_id)
    document = Document([], True)
    found.chapters[0].documents.append((document, "\n".join(lines[1:3])))
    assert notes.markdown(found).count("def load(path)") == 1
    assert "show(total)" in notes.markdown(found)


def test_old_records_still_open(store):
    lecture_id = store.add_lecture("예전")
    line = {"text": "    x = 1", "score": 0.9, "x0": 50, "y0": 0, "x1": 100, "y1": 20}
    store.db.execute("INSERT INTO scenes (lecture_id, started_at, captured_at, text, lines) VALUES (?, 0, 1, 'x', ?)",
                     (lecture_id, json.dumps([line])))
    assert notes.load(store, lecture_id).sections[0].screen == "x = 1"


def test_delete_lecture_removes_everything(store):
    lecture_id = store.add_lecture("강의")
    store.add_scene(lecture_id, 0, 1, boxes_of("x = 1"), 0)
    store.add_speeches(lecture_id, [Speech(0, 1, "말")])
    store.save_summary(lecture_id, "m", {"overall": [], "chapters": []})
    store.delete_lecture(lecture_id)
    for table in ("lectures", "scenes", "speeches", "summaries"):
        assert store.db.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0


def test_read_frames_uses_time(tmp_path):
    path = tmp_path / "강의.mp4"
    write_video(path, lecture()[:40])  # 10초
    times = [t for t, _ in read_frames(path)]
    assert times == [i * 0.5 for i in range(len(times))]
    assert 9 <= times[-1] <= 10
    assert duration(path) == 10


def test_missing_file(tmp_path):
    with pytest.raises(VideoOpenError):
        next(read_frames(tmp_path / "없음.mp4"))
