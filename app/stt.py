"""음성 인식: 영상의 말소리를 시각과 함께 글로 바꾸기."""

from __future__ import annotations

import platform
import sys
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

import numpy as np

MODEL = "large-v3-turbo"
SAMPLE_RATE = 16000
PAUSE = 0.7  # 이만큼(초) 쉬면 다른 문장으로 봄
MAX_LENGTH = 10.0  # 문장이 끝나지 않아도 이만큼(초)마다 나눔


@dataclass
class Speech:
    start: float  # 말을 시작한 때(초)
    end: float
    text: str


class Transcriber:
    """받아쓰기. 모델은 처음 쓸 때 한 번만 불러옵니다.

    language가 None이면 언어를 자동으로 고릅니다.
    device는 auto, cpu, mps(맥 GPU), cuda(NVIDIA GPU) 중 하나입니다.
    """

    def __init__(self, language: str | None = "ko", device: str = "auto"):
        self.language = language
        self.auto = device == "auto"
        self.device = _best_device() if self.auto else device
        self._model = None

    def run(self, audio: np.ndarray) -> list[Speech]:
        """16kHz 소리를 받아씁니다."""
        try:
            return self._run(audio)
        except RuntimeError as e:
            # 직접 고른 장치가 실패하면 숨기지 않는다. 자동으로 고른 GPU만 CPU로 다시 돌린다
            if not self.auto or self.device == "cpu":
                raise
            print(f"GPU로 받아쓰지 못해 CPU로 다시 돌립니다: {e}", file=sys.stderr)
            self.device, self._model = "cpu", None
            return self._run(audio)

    def _run(self, audio: np.ndarray) -> list[Speech]:
        if self._model is None:
            self._model = _load(self.device)
        segments, _ = self._model.transcribe(audio, language=self.language, vad_filter=True, word_timestamps=True)
        return split_sentences(word for segment in segments for word in segment.words or [])


def read_audio(path: Path, seconds: float | None = None) -> np.ndarray | None:
    """영상이나 소리 파일의 소리를 16kHz로 읽습니다. 소리가 없으면 None."""
    import av

    with av.open(str(path)) as container:
        if not container.streams.audio:
            return None
    from faster_whisper.audio import decode_audio

    audio = decode_audio(str(path), sampling_rate=SAMPLE_RATE)
    return audio[: int(seconds * SAMPLE_RATE)] if seconds else audio


def model_ready() -> bool:
    """음성 인식 모델을 이미 내려받았는지."""
    from faster_whisper import download_model

    try:
        download_model(MODEL, local_files_only=True)
    except FileNotFoundError:
        return False
    return True


def split_sentences(words: Iterable) -> list[Speech]:
    """단어를 문장 단위로 묶습니다.

    Whisper는 여러 문장을 20초 넘게 한 덩어리로 돌려주기도 합니다. 그대로 두면 여러 장면의
    설명이 한 장면에 몰리므로, 문장 부호나 쉬는 곳에서 나눕니다.
    """
    sentences: list[Speech] = []
    ended = True
    for word in words:
        if not word.word.strip():
            continue
        last = None if ended else sentences[-1]
        if last and word.start - last.end < PAUSE and word.end - last.start <= MAX_LENGTH:
            last.text += word.word
            last.end = word.end
        else:
            sentences.append(Speech(word.start, word.end, word.word.lstrip()))
        ended = word.word.rstrip().endswith((".", "?", "!", "。", "？", "！"))
    for sentence in sentences:
        sentence.text = sentence.text.strip()
    return sentences


def _load(device: str):
    from faster_whisper import WhisperModel

    options = {"device": device, "compute_type": "int8" if device == "cpu" else "default"}
    # 이미 받은 모델이면 인터넷에 연결하지 않는다
    return WhisperModel(MODEL, local_files_only=model_ready(), **options)


def _best_device() -> str:
    if sys.platform == "darwin":
        return "mps" if platform.machine() == "arm64" else "cpu"
    import ctranslate2

    return "cuda" if ctranslate2.get_cuda_device_count() else "cpu"
