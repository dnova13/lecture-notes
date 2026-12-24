"""실시간 기록: 캡처, 변화 감지, 글자 추출, 받아쓰기를 따로 돌려 서로 막지 않게 하기."""

from __future__ import annotations

import queue
import tempfile
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from app.awake import keep_awake
from app.detect import Scene, select_scenes
from app.pipeline import Options, SceneReader, save_image
from app.sources.live import SAMPLE_RATE, LiveSource
from app.store import Store

TICK = 0.5  # 화면을 확인하는 간격(초)
CHUNK_MIN = 10  # 받아쓰기에 한 번에 넘기는 소리의 최소 길이(초)
CHUNK_MAX = 25
QUIET = 0.3  # 이 길이(초)만큼 조용한 곳에서 소리를 자름


@dataclass(frozen=True)
class Status:
    seconds: float  # 녹화한 시간
    scenes: int  # 읽은 장면 수
    waiting: int  # 읽기를 기다리는 장면 수
    stopping: bool


class AudioBuffer:
    """시각이 붙은 소리 조각을 이어 붙이고, 말이 쉬는 곳에서 잘라 줍니다."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._parts: list[np.ndarray] = []
        self._start = 0  # 버퍼 첫 소리의 위치(샘플)
        self._size = 0

    def add(self, seconds: float, samples: np.ndarray) -> None:
        """seconds는 기록을 시작한 때부터 잰 시각. 소리가 끊긴 곳은 조용한 소리로 채웁니다."""
        with self._lock:
            position = round(seconds * SAMPLE_RATE)
            end = self._start + self._size
            if position + len(samples) <= 0:
                return
            if position < 0:
                samples, position = samples[-position:], 0
            if position - end > SAMPLE_RATE // 10:  # 0.1초까지의 차이는 시각이 흔들린 것
                self._append(np.zeros(position - end, np.float32))
            self._append(samples)

    def take(self, rest: bool = False) -> tuple[float, np.ndarray] | None:
        """(시작 시각, 소리). 아직 짧으면 None. rest면 남은 것을 모두 줍니다."""
        with self._lock:
            if not self._size or (not rest and self._size < CHUNK_MIN * SAMPLE_RATE):
                return None
            audio = np.concatenate(self._parts)
            cut = len(audio)
            if cut > CHUNK_MAX * SAMPLE_RATE or not rest:
                cut = self._quiet_point(audio[: CHUNK_MAX * SAMPLE_RATE])
                if cut is None:
                    self._parts = [audio]
                    return None
            start = self._start / SAMPLE_RATE
            self._parts, self._start, self._size = [audio[cut:]], self._start + cut, len(audio) - cut
            return start, audio[:cut]

    @staticmethod
    def _quiet_point(audio: np.ndarray) -> int | None:
        window = int(QUIET * SAMPLE_RATE)
        first = (CHUNK_MIN * SAMPLE_RATE) // 2
        count = (len(audio) - first) // window
        levels = np.sqrt(np.mean(audio[first : first + count * window].reshape(count, window) ** 2, axis=1))
        best = count - 1 - int(np.argmin(levels[::-1]))  # 똑같이 조용하면 뒤쪽
        loud = np.sqrt(np.mean(audio**2))
        if levels[best] > loud * 0.2 and len(audio) < CHUNK_MAX * SAMPLE_RATE:
            return None  # 쉬는 곳이 아직 없으면 더 기다린다
        return first + best * window + window // 2

    def _append(self, samples: np.ndarray) -> None:
        self._parts.append(samples)
        self._size += len(samples)


class Recorder:
    """캡처를 시작하고, 멈추면 남은 처리를 마칩니다.

    화면은 임시 폴더에 파일로 쌓아 두고 차례로 읽습니다. 글자 추출이 밀려도 캡처가 끊기거나
    메모리가 차지 않습니다. 읽은 화면은 바로 지웁니다.
    """

    def __init__(self, db: Path, title: str, source: LiveSource, options: Options,
                 on_error: Callable[[str], None] = lambda message: None):
        self._db, self._title, self._source, self._options = db, title, source, options
        self._on_error = on_error
        self._stop = threading.Event()
        self._detected = threading.Event()  # 변화 감지가 끝남
        self._frame: np.ndarray | None = None
        self._audio = AudioBuffer()
        self._waiting: queue.Queue[tuple[float, float, Path]] = queue.Queue()
        self._read = 0
        self._zero = self._ended = 0.0
        self._worker: threading.Thread | None = None
        self._failure: BaseException | None = None
        self._aborted = False
        self.lecture_id: int | None = None

    def start(self) -> None:
        """캡처를 시작합니다. 시작할 수 없으면 CaptureError가 나고 기록은 남지 않습니다."""
        self._zero = time.monotonic()
        self._source.start(self._got_frame, self._got_audio, self._source_failed)
        with Store(self._db) as store:
            self.lecture_id = store.add_lecture(self._title)
        self._worker = threading.Thread(target=self._run, name="recorder")
        self._worker.start()

    def stop(self) -> None:
        """캡처를 멈춥니다. 남은 장면과 소리는 계속 처리되니 wait로 기다립니다."""
        if not self._stop.is_set():
            self._ended = time.monotonic()
            self._stop.set()
            self._source.stop()

    def abort(self) -> None:
        """앱을 끝낼 때 씁니다. 캡처를 멈추고 남은 장면과 소리는 버립니다. 기록은 미완료로 남습니다."""
        self._aborted = True
        self.stop()
        self._worker.join(30)

    def wait(self, timeout: float | None = None) -> bool:
        """처리가 모두 끝났으면 True. 처리 중에 난 오류는 여기서 다시 냅니다."""
        self._worker.join(timeout)
        if self._worker.is_alive():
            return False
        if self._failure:
            raise self._failure
        return True

    @property
    def status(self) -> Status:
        end = self._ended if self._stop.is_set() else time.monotonic()
        return Status(end - self._zero, self._read, self._waiting.qsize(), self._stop.is_set())

    # 캡처 쪽 스레드가 부르는 함수. 오래 걸리는 일을 하지 않는다
    def _got_frame(self, image: np.ndarray) -> None:
        self._frame = image

    def _got_audio(self, at: float, samples: np.ndarray) -> None:
        if self._options.speech and not self._stop.is_set():
            self._audio.add(at - self._zero, samples)

    def _source_failed(self, message: str) -> None:
        self._on_error(message)

    # 처리 쪽 스레드
    def _run(self) -> None:
        with keep_awake(), tempfile.TemporaryDirectory(prefix="lecture-notes-") as folder:
            jobs = [(self._detect, Path(folder)), (self._read_scenes,), (self._transcribe,)]
            threads = [threading.Thread(target=self._guard, args=job) for job in jobs]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
        if self._failure is None and not self._aborted:
            with Store(self._db) as store:
                store.finish_lecture(self.lecture_id)

    def _guard(self, job, *args) -> None:
        try:
            job(*args)
        except Exception as e:
            self._failure = self._failure or e
            self._on_error(f"기록 처리 오류: {e}")
        finally:
            if job == self._detect:
                self._detected.set()

    def _frames(self) -> Iterator[tuple[float, np.ndarray]]:
        """TICK마다 가장 최근 화면을 내보냅니다."""
        while not self._stop.wait(TICK):
            if self._frame is not None:
                yield time.monotonic() - self._zero, self._frame

    def _detect(self, folder: Path) -> None:
        scenes: Iterator[Scene] = select_scenes(self._frames(), ignore=self._options.ignore)
        for number, scene in enumerate(scenes):
            path = folder / f"{number}.png"
            save_image(path, scene.image)
            self._waiting.put((scene.started_at, scene.captured_at, path))

    def _read_scenes(self) -> None:
        reader = None
        with Store(self._db) as store:
            while not self._aborted:
                try:
                    started, captured, path = self._waiting.get(timeout=TICK)
                except queue.Empty:
                    if self._detected.is_set() and self._waiting.empty():
                        return
                    continue
                reader = reader or SceneReader(self._options)
                image = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)
                path.unlink()
                boxes = reader.read(Scene(started, captured, image))
                store.add_scene(self.lecture_id, started, captured, boxes, image.shape[0])
                self._read += 1

    def _transcribe(self) -> None:
        if not self._options.speech:
            return
        from app.stt import Speech, Transcriber

        transcriber = Transcriber(self._options.language, self._options.stt_device)
        with Store(self._db) as store:
            while not self._aborted:
                stopped = self._stop.wait(TICK)
                chunk = self._audio.take(rest=stopped)
                if chunk is None:
                    if stopped:
                        return
                    continue
                start, audio = chunk
                store.add_speeches(self.lecture_id, [Speech(s.start + start, s.end + start, s.text)
                                                     for s in transcriber.run(audio)])
