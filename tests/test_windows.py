"""윈도우 입력을 가짜 라이브러리로 확인합니다. 실제 캡처는 윈도우 PC에서 봐야 합니다."""

import sys
import time
from contextlib import contextmanager
from types import SimpleNamespace

import numpy as np
import pytest

from app.sources.live import CaptureError, Target
from app.sources.windows import AUDIO_BLOCK, Source


@pytest.fixture
def fakes(monkeypatch):
    state = SimpleNamespace(options=None, handlers={}, stopped=False, fail=False)

    class WindowsCapture:
        def __init__(self, **options):
            state.options = options

        def event(self, handler):
            state.handlers[handler.__name__] = handler
            return handler

        def start_free_threaded(self):
            if state.fail:
                raise OSError("창 없음")
            return SimpleNamespace(stop=lambda: setattr(state, "stopped", True))

    class Recorder:
        def record(self, count):
            time.sleep(0.01)
            return np.ones((count, 1), np.float64)

    @contextmanager
    def recorder(**options):
        yield Recorder()

    monkeypatch.setitem(sys.modules, "windows_capture", SimpleNamespace(WindowsCapture=WindowsCapture))
    monkeypatch.setitem(sys.modules, "soundcard", SimpleNamespace(
        default_speaker=lambda: SimpleNamespace(id="s"),
        get_microphone=lambda id, include_loopback: SimpleNamespace(recorder=recorder)))
    return state


def test_capture(fakes):
    frames, audio, errors = [], [], []
    source = Source(Target("window", 77, "창"), (0, 0, 0.5, 1))
    source.start(frames.append, lambda t, x: audio.append((t, x)), errors.append)
    assert fakes.options["window_hwnd"] == 77 and fakes.options["cursor_capture"] is False
    fakes.handlers["on_frame_arrived"](SimpleNamespace(frame_buffer=np.zeros((10, 20, 4), np.uint8)), None)
    time.sleep(0.1)
    source.stop()
    fakes.handlers["on_closed"]()
    assert frames[0].shape == (10, 10, 3) and fakes.stopped and errors == []
    assert audio[0][1].shape == (AUDIO_BLOCK,) and audio[0][1].dtype == np.float32
    assert abs(audio[0][0] - time.monotonic()) < 5


def test_start_failure(fakes):
    fakes.fail = True
    with pytest.raises(CaptureError):
        Source(Target("display", 1, "화면")).start(print, print, print)
