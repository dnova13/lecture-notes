"""윈도우 실시간 입력. 화면은 Windows Graphics Capture, 소리는 WASAPI 루프백으로 받습니다."""

from __future__ import annotations

import ctypes
import threading
import time
from ctypes import wintypes

import numpy as np

from app.sources.live import SAMPLE_RATE, CaptureError, OnAudio, OnError, OnFrame, Target, crop

INTERVAL_MS = 500
AUDIO_BLOCK = SAMPLE_RATE // 5  # 한 번에 읽는 소리 (0.2초)


def list_targets() -> list[Target]:
    user32 = ctypes.windll.user32
    out: list[Target] = []

    def add_monitor(_monitor, _dc, rect, _data):
        r = rect.contents
        number = len(out) + 1
        out.append(Target("display", number, f"화면 {number} 전체", r.left, r.top, r.right - r.left, r.bottom - r.top))
        return True

    monitor_proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC,
                                      ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)
    user32.EnumDisplayMonitors(None, None, monitor_proc(add_monitor), 0)

    def add_window(handle, _data):
        length = user32.GetWindowTextLengthW(handle)
        if length and user32.IsWindowVisible(handle) and not user32.IsIconic(handle):
            title = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(handle, title, length + 1)
            rect = wintypes.RECT()
            user32.GetWindowRect(handle, ctypes.byref(rect))
            if rect.right - rect.left >= 200 and rect.bottom - rect.top >= 150 and title.value != "Program Manager":
                out.append(Target("window", int(handle), title.value))
        return True

    window_proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user32.EnumWindows(window_proc(add_window), 0)
    return out


class Source:
    def __init__(self, target: Target, region: tuple[float, float, float, float] | None = None):
        self._target = target
        self._region = region
        self._control = None
        self._stopping = threading.Event()
        self._audio_thread: threading.Thread | None = None

    def start(self, on_frame: OnFrame, on_audio: OnAudio, on_error: OnError) -> None:
        from windows_capture import WindowsCapture

        where = ({"monitor_index": self._target.id} if self._target.kind == "display"
                 else {"window_hwnd": self._target.id})
        # draw_border는 윈도우 10에서 바꿀 수 없어 그대로 둔다
        capture = WindowsCapture(cursor_capture=False, minimum_update_interval=INTERVAL_MS, **where)

        @capture.event
        def on_frame_arrived(frame, _control):
            on_frame(crop(frame.frame_buffer[:, :, :3], self._region).copy())

        @capture.event
        def on_closed():
            if not self._stopping.is_set():
                on_error("캡처하던 창이나 화면이 닫혔습니다.")

        try:
            self._control = capture.start_free_threaded()
        except Exception as e:  # 네이티브 모듈이 여러 종류의 예외를 낸다
            raise CaptureError(f"캡처를 시작할 수 없습니다: {e}") from e
        self._audio_thread = threading.Thread(target=self._record, args=(on_audio, on_error), daemon=True)
        self._audio_thread.start()

    def _record(self, on_audio: OnAudio, on_error: OnError) -> None:
        try:
            import soundcard

            speaker = soundcard.default_speaker()
            loopback = soundcard.get_microphone(speaker.id, include_loopback=True)
            with loopback.recorder(samplerate=SAMPLE_RATE, channels=1, blocksize=AUDIO_BLOCK) as recorder:
                while not self._stopping.is_set():
                    samples = recorder.record(AUDIO_BLOCK).reshape(-1).astype(np.float32)
                    on_audio(time.monotonic() - len(samples) / SAMPLE_RATE, samples)
        except Exception as e:  # 스피커가 없거나 바뀐 경우. 화면 캡처는 계속한다
            if not self._stopping.is_set():
                on_error(f"컴퓨터 소리를 받을 수 없어 화면만 기록합니다: {e}")

    def stop(self) -> None:
        self._stopping.set()
        if self._control is not None:
            self._control.stop()
            self._control = None
        if self._audio_thread is not None:
            self._audio_thread.join(timeout=5)
