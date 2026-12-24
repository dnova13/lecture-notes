"""영상 하나를 처리해 저장하기. 명령줄과 앱 화면이 함께 씁니다."""

from __future__ import annotations

import tempfile
import threading
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from itertools import takewhile
from pathlib import Path

import cv2

from app.awake import keep_awake
from app.detect import Rect, Scene, select_scenes
from app.sources.file import duration, read_frames
from app.sources.youtube import download, is_url, video_url
from app.store import Store

Report = Callable[[str, float | None], None]  # (안내 문구, 진행률 0~1 또는 모름)


class Cancelled(Exception):
    """사용자가 처리를 멈춤."""


@dataclass
class Options:
    minutes: float | None = None  # 앞에서부터 이만큼만
    region: Rect | None = None
    ignore: tuple[Rect, ...] = ()
    rec_model: str | None = None
    speech: bool = True
    language: str | None = "ko"
    stt_device: str = "auto"
    scenes_dir: Path | None = None  # 고른 장면을 확인용으로 남길 폴더

    @property
    def seconds(self) -> float | None:
        return self.minutes * 60 if self.minutes else None


def process(db: Path, source: str, options: Options, report: Report,
            cancel: threading.Event | None = None) -> int:
    """동영상 파일이나 유튜브 링크를 처리하고 강의 번호를 돌려줍니다."""
    cancel = cancel or threading.Event()

    def step(message: str, fraction: float | None = None) -> None:
        if cancel.is_set():
            raise Cancelled
        report(message, fraction)

    with keep_awake():
        if not is_url(source):
            path = Path(source)
            return _process_file(db, path, path, path.stem, options, step)
        video_url(source)  # 유튜브가 아니면 바로 멈춘다
        # 원본 영상은 남기지 않는다. 처리가 끝나거나 중간에 멈추면 폴더째 지워진다
        with tempfile.TemporaryDirectory(prefix="lecture-notes-") as folder:
            step("유튜브 영상을 내려받는 중")
            got = download(source, Path(folder), lambda f: step("유튜브 영상을 내려받는 중", f))
            return _process_file(db, got.video, got.audio, got.title, options, step)


def pick_scenes(path: Path, options: Options) -> Iterator[Scene]:
    frames = read_frames(path)
    if options.seconds:
        frames = takewhile(lambda item: item[0] <= options.seconds, frames)
    return select_scenes(frames, region=options.region, ignore=options.ignore)


def _process_file(db: Path, video: Path, audio: Path, title: str, options: Options, step: Report) -> int:
    scenes = pick_scenes(video, options)
    scene = next(scenes)  # 영상을 열 수 없으면 강의를 만들기 전에 멈춘다
    length = duration(video)
    if options.seconds:
        length = min(length, options.seconds) if length else options.seconds
    with Store(db) as store:
        lecture_id = store.add_lecture(title)
        if options.speech:
            _transcribe(store, lecture_id, audio, options, step)
        step("화면의 글자를 읽는 중", 0.0)
        reader = SceneReader(options)
        while scene is not None:
            boxes = reader.read(scene)
            store.add_scene(lecture_id, scene.started_at, scene.captured_at, boxes, scene.image.shape[0])
            step("화면의 글자를 읽는 중", min(1.0, scene.captured_at / length) if length else None)
            scene = next(scenes, None)
        store.finish_lecture(lecture_id)
    return lecture_id


def _transcribe(store: Store, lecture_id: int, audio: Path, options: Options, step: Report) -> None:
    from app.stt import Transcriber, model_ready, read_audio  # 불러오는 데 오래 걸려 필요할 때만

    samples = read_audio(audio, options.seconds)
    if samples is None:
        return
    if not model_ready():
        step("음성 인식 모델을 처음 한 번 내려받는 중 (약 1.6GB)")
    else:
        step("말소리를 받아쓰는 중")
    store.add_speeches(lecture_id, Transcriber(options.language, options.stt_device).run(samples))


class SceneReader:
    """장면에서 글자를 읽습니다. 확인용 폴더가 있으면 이미지도 남깁니다."""

    def __init__(self, options: Options):
        from app.ocr import OcrConfig, read_boxes

        self._read = read_boxes
        self._config = OcrConfig(rec_model=options.rec_model) if options.rec_model else OcrConfig()
        self._folder = options.scenes_dir
        self._count = 0

    def read(self, scene: Scene):
        self._count += 1
        if self._folder:
            save_image(self._folder / f"{self._count:04d}_{scene.captured_at:08.1f}.png", scene.image)
        return self._read(scene.image, self._config)


def save_image(path: Path, image) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imencode(path.suffix, image)[1].tofile(path)  # imwrite는 윈도우에서 한글 경로를 못 씀
