import numpy as np
import pytest

from app.detect import DetectConfig, changed, select_scenes
from tests.synth import CODE, code_screen, lecture, slide


def gray(image):
    return image[:, :, 1]


def held(*parts, step=0.5):
    """(화면, 초) 목록을 (시각, 화면)으로 펼칩니다."""
    t = 0
    for image, seconds in parts:
        for _ in range(int(seconds / step)):
            yield t * step, image
            t += 1


def test_cursor_blink_is_ignored():
    assert not changed(gray(code_screen(CODE, True)), gray(code_screen(CODE, False)), DetectConfig())


@pytest.mark.parametrize("a,b", [("x = 1", "x = 7"), ("x = 0", "x = O"), ("a = b", "a = b;"),
                                 ("a.b", "a,b"), ("total = l", "total = 1"), ("x = ", "x = l")])
def test_single_character_change_is_seen(a, b):
    assert changed(gray(code_screen(a)), gray(code_screen(b)), DetectConfig())


def test_lecture_picks_finished_code_and_slides():
    scenes = list(select_scenes(lecture()))
    assert len(scenes) <= 6
    images = [s.image for s in scenes]
    assert np.array_equal(images[0], slide("List and Loop"))
    assert np.array_equal(images[-1], slide("Summary"))
    config = DetectConfig()
    assert any(not changed(gray(i), gray(code_screen(CODE)), config) for i in images)


def test_scene_time_is_when_change_began():
    scenes = list(select_scenes(held((slide("A"), 5), (slide("B"), 5))))
    assert [(s.started_at, s.captured_at) for s in scenes] == [(0, 1.5), (5, 6.5)]


def test_constant_motion_is_sampled_every_max_wait():
    frames = ((i * 0.5, code_screen(str(i) * 5)) for i in range(60))
    assert [s.captured_at for s in select_scenes(frames)] == [10, 20.5, 29.5]


def test_change_at_the_end_is_kept():
    assert len(list(select_scenes(held((slide("A"), 5), (slide("B"), 1))))) == 2


def test_ignored_area_does_not_make_scenes():
    base = code_screen(CODE)
    rng = np.random.default_rng(0)

    def frames():
        for i in range(40):
            image = base.copy()
            image[800:1000, 1500:1800] = rng.integers(0, 255, (200, 300, 3))
            yield i * 0.5, image

    assert len(list(select_scenes(frames(), ignore=[(1500, 800, 300, 200)]))) == 1
    assert len(list(select_scenes(frames(), region=(0, 0, 1400, 700)))) == 1
