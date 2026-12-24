from types import SimpleNamespace

import pytest

from app import stt
from app.merge import CHAPTER_MAX, make_chapters, make_sections
from app.stt import Speech
from app.track import Change, Document
from tests.synth import lecture, write_video


def scene(start, end, text):
    return start, end, [Change(Document([], False), [text], text)]


def speech(start, end, text="말"):
    return {"start": start, "end": end, "text": text}


def test_speech_goes_to_the_scene_on_screen():
    sections = make_sections(
        [scene(0, 1.5, "제목"), (5, 6, []), scene(10, 12, "코드")],
        [speech(0, 4, "소개"), speech(8, 11, "아직 제목"), speech(9, 13, "코드 설명"), speech(20, 25, "더 설명")],
    )
    assert [(s.start, s.end, s.screen, s.speech) for s in sections] == [
        (0, 10, "제목", ["소개", "아직 제목"]),
        (10, 25, "코드", ["코드 설명", "더 설명"]),
    ]


def test_speech_before_first_scene_and_without_scenes():
    sections = make_sections([scene(5, 6, "코드")], [speech(0, 2, "인사"), speech(6, 8, "설명")])
    assert [(s.start, s.end, s.screen, s.speech) for s in sections] == [(0, 5, "", ["인사"]), (5, 8, "코드", ["설명"])]
    assert make_sections([], [speech(1, 2, "말")])[0].speech == ["말"]
    assert make_sections([], []) == [] and make_chapters([], []) == []


def test_chapters_start_at_new_screens():
    scenes = [scene(t, t + 2, f"화면 {t}") for t in (0, 60, 200, 300, 450)]
    speeches = [speech(t, t + 5, str(t)) for t in range(0, 500, 10)]
    chapters = make_chapters(make_sections(scenes, speeches), speeches)
    assert [(c.start, c.end) for c in chapters] == [(0, 200), (200, 495)]  # 끝의 45초는 앞에 붙임
    assert [s for c in chapters for s in c.speech] == [s["text"] for s in speeches]


def test_long_still_screen_is_split():
    speeches = [speech(t, t + 5) for t in range(0, 1500, 10)]
    chapters = make_chapters(make_sections([scene(0, 2, "화면")], speeches), speeches)
    assert len(chapters) == 4
    assert all(c.end - c.start <= CHAPTER_MAX + 10 for c in chapters)
    assert sum(len(c.speech) for c in chapters) == len(speeches)


def test_split_sentences():
    def word(start, end, text):
        return SimpleNamespace(start=start, end=end, word=text)

    result = stt.split_sentences([
        word(0, 1, " 리스트를"), word(1, 2, " 만듭니다."), word(2, 3, " 버전"), word(3, 4, " 3"), word(4, 5, ".5"),
        word(5, 5, " "), word(7, 8, " 다음은"),
    ])
    assert result == [Speech(0, 2, "리스트를 만듭니다."), Speech(2, 5, "버전 3.5"), Speech(7, 8, "다음은")]
    long = stt.split_sentences(word(i, i + 1, " 말") for i in range(25))
    assert [(s.start, s.end) for s in long] == [(0, 10), (10, 20), (20, 25)]


def test_video_without_sound(tmp_path):
    path = tmp_path / "무음.mp4"
    write_video(path, lecture()[:8])
    assert stt.read_audio(path) is None


@pytest.fixture
def broken_gpu(monkeypatch):
    def load(device):
        if device != "cpu":
            raise RuntimeError("GPU 오류")
        words = [SimpleNamespace(start=0, end=1, word="CPU 결과")]
        return SimpleNamespace(transcribe=lambda *a, **k: ([SimpleNamespace(words=words)], None))

    monkeypatch.setattr(stt, "_best_device", lambda: "mps")
    monkeypatch.setattr(stt, "_load", load)


def test_auto_falls_back_to_cpu(broken_gpu):
    assert stt.Transcriber().run([])[0].text == "CPU 결과"


def test_chosen_device_failure_is_not_hidden(broken_gpu):
    with pytest.raises(RuntimeError):
        stt.Transcriber(device="mps").run([])
