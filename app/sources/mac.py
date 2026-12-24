"""맥 실시간 입력 (ScreenCaptureKit). 화면과 컴퓨터 소리를 같은 시계로 받습니다."""

from __future__ import annotations

import threading

import CoreMedia
import dispatch
import numpy as np
import objc
import Quartz
import ScreenCaptureKit as SCK
from Foundation import NSObject

from app.sources.live import (SAMPLE_RATE, CaptureError, OnAudio, OnError, OnFrame, PermissionNeeded, Target, crop)

FPS = 2
MAX_WIDTH = 2560  # 이보다 큰 화면은 줄여서 받음
TIMEOUT = 10.0
BGRA = 0x42475241  # 'BGRA'
OWN_WINDOWS = {"Window Server", "Dock", "Control Center", "제어 센터", "Notification Center", "알림 센터"}


def _wait(start, what: str):
    """완료 콜백을 기다립니다. start에 콜백을 넘기고 결과를 돌려줍니다."""
    done, box = threading.Event(), {}

    def finish(*values):
        box["values"] = values
        done.set()

    start(finish)
    if not done.wait(TIMEOUT):
        raise CaptureError(f"{what} 응답이 없습니다.")
    return box["values"]


def _content():
    if not Quartz.CGPreflightScreenCaptureAccess():
        Quartz.CGRequestScreenCaptureAccess()  # 처음 한 번만 시스템 안내창이 뜬다
        raise PermissionNeeded(
            "화면 기록 권한이 필요합니다. 시스템 설정 > 개인정보 보호 및 보안 > 화면 및 시스템 오디오 녹음에서 "
            "이 앱을 허용한 뒤 앱을 다시 켜십시오."
        )
    content, error = _wait(
        lambda done: SCK.SCShareableContent.getShareableContentExcludingDesktopWindows_onScreenWindowsOnly_completionHandler_(
            True, True, done), "화면 목록")
    if content is None:
        raise CaptureError(f"화면 목록을 읽을 수 없습니다: {error.localizedDescription() if error else ''}")
    return content


def list_targets() -> list[Target]:
    content = _content()
    out = []
    for number, display in enumerate(content.displays(), 1):
        frame = display.frame()
        out.append(Target("display", display.displayID(), f"화면 {number} 전체", frame.origin.x, frame.origin.y,
                          frame.size.width, frame.size.height))
    for window in content.windows():
        app = window.owningApplication()
        name = app.applicationName() if app else ""
        size = window.frame().size
        if not name or name in OWN_WINDOWS or window.windowLayer() != 0 or size.width < 200 or size.height < 150:
            continue
        title = window.title() or ""
        out.append(Target("window", window.windowID(), f"{name} - {title}" if title else name))
    return out


class _Output(NSObject):
    """ScreenCaptureKit이 부르는 객체. 여기서 난 예외는 파이썬 밖으로 나가지 않게 막습니다."""

    def initWithSource_(self, source):
        self = objc.super(_Output, self).init()
        if self is not None:
            self.source = source
        return self

    def stream_didOutputSampleBuffer_ofType_(self, stream, sample, kind):
        try:
            self.source._received(sample, kind)
        except Exception as e:  # 콜백의 예외는 앱을 끝내 버리므로 오류로 알린다
            self.source._failed(f"캡처 처리 오류: {e}")

    def stream_didStopWithError_(self, stream, error):
        self.source._failed(f"캡처가 멈췄습니다: {error.localizedDescription()}")


class Source:
    def __init__(self, target: Target, region: tuple[float, float, float, float] | None = None):
        self._target = target
        self._region = region
        self._stream = None
        self._output = None
        self._failed_once = False

    def start(self, on_frame: OnFrame, on_audio: OnAudio, on_error: OnError) -> None:
        self._on_frame, self._on_audio, self._on_error = on_frame, on_audio, on_error
        content = _content()
        config = SCK.SCStreamConfiguration.alloc().init()
        if self._target.kind == "display":
            found = next((d for d in content.displays() if d.displayID() == self._target.id), None)
            if found is None:
                raise CaptureError("고른 화면을 찾을 수 없습니다.")
            content_filter = SCK.SCContentFilter.alloc().initWithDisplay_excludingWindows_(found, [])
        else:
            found = next((w for w in content.windows() if w.windowID() == self._target.id), None)
            if found is None:
                raise CaptureError("고른 창을 찾을 수 없습니다. 창이 닫혔거나 최소화되었는지 확인하십시오.")
            content_filter = SCK.SCContentFilter.alloc().initWithDesktopIndependentWindow_(found)
        rect, scale = content_filter.contentRect(), content_filter.pointPixelScale()
        width, height = rect.size.width * scale, rect.size.height * scale
        shrink = min(1.0, MAX_WIDTH / width)
        config.setWidth_(round(width * shrink))
        config.setHeight_(round(height * shrink))
        config.setPixelFormat_(BGRA)
        config.setMinimumFrameInterval_(CoreMedia.CMTimeMake(1, FPS))
        config.setShowsCursor_(False)  # 마우스가 움직일 때마다 장면이 바뀐 것으로 잡히지 않게 한다
        config.setCapturesAudio_(True)
        config.setSampleRate_(SAMPLE_RATE)
        config.setChannelCount_(1)
        config.setExcludesCurrentProcessAudio_(True)

        self._output = _Output.alloc().initWithSource_(self)
        self._stream = SCK.SCStream.alloc().initWithFilter_configuration_delegate_(content_filter, config, self._output)
        for kind in (SCK.SCStreamOutputTypeScreen, SCK.SCStreamOutputTypeAudio):
            queue = dispatch.dispatch_queue_create(b"lecture-notes.capture", None)
            ok, error = self._stream.addStreamOutput_type_sampleHandlerQueue_error_(self._output, kind, queue, None)
            if not ok:
                raise CaptureError(f"캡처를 준비할 수 없습니다: {error.localizedDescription()}")
        (error,) = _wait(self._stream.startCaptureWithCompletionHandler_, "캡처 시작")
        if error is not None:
            self._stream = None
            raise CaptureError(f"캡처를 시작할 수 없습니다: {error.localizedDescription()}")

    def stop(self) -> None:
        stream, self._stream = self._stream, None
        if stream is not None:
            self._failed_once = True  # 우리가 멈춘 것은 오류로 알리지 않는다
            _wait(stream.stopCaptureWithCompletionHandler_, "캡처 정지")

    def _received(self, sample, kind) -> None:
        if kind == SCK.SCStreamOutputTypeScreen:
            image = frame_from(sample)
            if image is not None:
                self._on_frame(crop(image, self._region))
        elif kind == SCK.SCStreamOutputTypeAudio:
            samples = audio_from(sample)
            if samples is not None:
                time = CoreMedia.CMTimeGetSeconds(CoreMedia.CMSampleBufferGetPresentationTimeStamp(sample))
                self._on_audio(time, samples)

    def _failed(self, message: str) -> None:
        if not self._failed_once:
            self._failed_once = True
            self._on_error(message)


def frame_from(sample) -> np.ndarray | None:
    """화면 버퍼를 BGR 배열로 복사합니다. 화면이 그대로면 이미지가 없어 None."""
    buffer = CoreMedia.CMSampleBufferGetImageBuffer(sample)
    if buffer is None:
        return None
    read_only = 1
    if Quartz.CVPixelBufferLockBaseAddress(buffer, read_only) != 0:
        return None
    try:
        width, height = Quartz.CVPixelBufferGetWidth(buffer), Quartz.CVPixelBufferGetHeight(buffer)
        stride = Quartz.CVPixelBufferGetBytesPerRow(buffer)
        raw = Quartz.CVPixelBufferGetBaseAddress(buffer).as_buffer(stride * height)
        pixels = np.frombuffer(raw, np.uint8).reshape(height, stride)[:, : width * 4].reshape(height, width, 4)
        return pixels[:, :, :3].copy()
    finally:
        Quartz.CVPixelBufferUnlockBaseAddress(buffer, read_only)


def audio_from(sample) -> np.ndarray | None:
    """소리 버퍼를 한 채널 float32 배열로 복사합니다."""
    block = CoreMedia.CMSampleBufferGetDataBuffer(sample)
    if block is None:
        return None
    length = CoreMedia.CMBlockBufferGetDataLength(block)
    status, data = CoreMedia.CMBlockBufferCopyDataBytes(block, 0, length, None)
    if status != 0 or not length:
        return None
    return np.frombuffer(data, np.float32).copy()
