import sys
import threading
import time

import numpy as np
import pytest

from app import notes, recorder
from app.layout import Box
from app.pipeline import Options
from app.recorder import AudioBuffer, Recorder
from app.sources.live import SAMPLE_RATE, crop
from app.store import Store
from app.stt import Speech
from tests.synth import code_screen, slide


def tone(seconds, level=0.5):
    return np.sin(np.arange(int(seconds * SAMPLE_RATE)) * 0.1).astype(np.float32) * level


def test_audio_is_cut_at_quiet_point():
    buffer = AudioBuffer()
    buffer.add(0, tone(8))
    assert buffer.take() is None
    buffer.add(8, np.zeros(SAMPLE_RATE, np.float32))
    buffer.add(9, tone(6))
    start, audio = buffer.take()
    assert start == 0 and 8 <= len(audio) / SAMPLE_RATE <= 9
    start, rest = buffer.take(rest=True)
    assert start == len(audio) / SAMPLE_RATE and len(audio) + len(rest) == 15 * SAMPLE_RATE
    assert buffer.take(rest=True) is None


def test_audio_without_pause_is_cut_at_max():
    buffer = AudioBuffer()
    buffer.add(0, tone(60))
    total, count = 0, 0
    while chunk := buffer.take(rest=True):
        assert chunk[0] * SAMPLE_RATE == total
        assert len(chunk[1]) <= recorder.CHUNK_MAX * SAMPLE_RATE
        total, count = total + len(chunk[1]), count + 1
    assert total == 60 * SAMPLE_RATE and count >= 3


def test_audio_gap_keeps_time():
    buffer = AudioBuffer()
    buffer.add(-0.5, tone(1))
    buffer.add(5, tone(1))
    start, audio = buffer.take(rest=True)
    assert start == 0 and len(audio) == 6 * SAMPLE_RATE
    assert not audio[SAMPLE_RATE : 5 * SAMPLE_RATE].any()


def test_crop_uses_fractions():
    assert crop(np.zeros((100, 200, 3)), (0.5, 0.25, 0.25, 0.5)).shape == (50, 50, 3)


class FakeSource:
    def __init__(self):
        self.stopped = False

    def start(self, on_frame, on_audio, on_error):
        self.on_frame, self.on_audio, self.on_error = on_frame, on_audio, on_error

    def stop(self):
        self.stopped = True


@pytest.fixture
def slow_reader(monkeypatch):
    """화면마다 0.5초 걸리는 가짜 OCR."""
    class Reader:
        def __init__(self, options):
            pass

        def read(self, scene):
            time.sleep(0.5)
            text = "slide" if scene.image.mean() > 128 else "x = 1"
            return [Box(text, 0.9, 0, 0, 100, 20)]

    monkeypatch.setattr(recorder, "SceneReader", Reader)


def test_recording_end_to_end(tmp_path, monkeypatch, slow_reader):
    monkeypatch.setattr("app.stt.Transcriber.run", lambda self, audio: [Speech(0.5, 1, f"{len(audio) / 16000:.0f}초")])
    source, db = FakeSource(), tmp_path / "notes.db"
    rec = Recorder(db, "실시간", source, Options())
    rec.start()
    began = time.monotonic()
    source.on_frame(slide("A"))
    source.on_audio(began, tone(3))
    time.sleep(2.6)
    source.on_frame(code_screen("x = 1"))
    time.sleep(1)
    rec.stop()  # 멈추지 않은 마지막 화면도 남아야 한다
    assert rec.wait(10) and source.stopped
    with Store(db) as store:
        found = notes.load(store, rec.lecture_id)
    assert found.finished
    assert [s.screen for s in found.sections] == ["slide", "x = 1"]
    assert found.sections[0].speech == ["3초"]
    assert 2 <= found.sections[1].start <= 3.5
    assert threading.active_count() < 10


def test_failure_is_reported(tmp_path, monkeypatch):
    def broken(options):
        raise RuntimeError("모델 오류")

    monkeypatch.setattr(recorder, "SceneReader", broken)
    source, errors, db = FakeSource(), [], tmp_path / "notes.db"
    rec = Recorder(db, "실시간", source, Options(speech=False), errors.append)
    rec.start()
    source.on_frame(slide("A"))
    time.sleep(0.8)
    rec.stop()
    with pytest.raises(RuntimeError, match="모델 오류"):
        rec.wait(10)
    assert errors
    with Store(db) as store:
        assert store.lecture(rec.lecture_id)["finished_at"] is None


@pytest.mark.skipif(sys.platform != "darwin", reason="맥 전용")
def test_mac_buffers():
    import CoreMedia
    import Quartz

    from app.sources.mac import BGRA, frame_from

    status, pixels = Quartz.CVPixelBufferCreate(None, 30, 20, BGRA, None, None)
    assert status == 0
    Quartz.CVPixelBufferLockBaseAddress(pixels, 0)
    stride = Quartz.CVPixelBufferGetBytesPerRow(pixels)
    raw = np.frombuffer(Quartz.CVPixelBufferGetBaseAddress(pixels).as_buffer(stride * 20), np.uint8).reshape(20, stride)
    raw[:] = 0
    raw[5, 7 * 4 : 7 * 4 + 4] = (1, 2, 3, 255)
    Quartz.CVPixelBufferUnlockBaseAddress(pixels, 0)
    status, form = CoreMedia.CMVideoFormatDescriptionCreateForImageBuffer(None, pixels, None)
    zero = CoreMedia.CMTimeMake(0, 1)
    status, sample = CoreMedia.CMSampleBufferCreateReadyWithImageBuffer(None, pixels, form, (zero, zero, zero), None)
    assert status == 0
    image = frame_from(sample)
    assert image.shape == (20, 30, 3)
    assert image[5, 7].tolist() == [1, 2, 3] and image.sum() == 6
