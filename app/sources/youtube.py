"""유튜브 링크 입력. 영상을 임시 폴더에 내려받아 동영상 파일로 넘깁니다."""

from __future__ import annotations

import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

RETRIES = 3
RETRY_WAIT = 1.0  # 초. 다시 할 때마다 늘린다
HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com"}
VIDEO_ID = re.compile(r"[A-Za-z0-9_-]{11}")


class YoutubeError(ValueError):
    """유튜브 링크가 아니거나 영상을 받을 수 없을 때."""


@dataclass
class Download:
    video: Path
    audio: Path  # 소리가 따로 없으면 video와 같음
    title: str


def is_url(value: str) -> bool:
    return re.match(r"https?://", value, re.IGNORECASE) is not None


def video_url(value: str) -> str:
    """유튜브 영상 링크를 확인하고 영상 하나만 가리키는 주소로 바꿉니다.

    재생 목록 같은 나머지 정보는 버리고, 유튜브가 아닌 주소는 거절합니다.
    """
    try:
        parts = urlsplit(value.strip())
        host = parts.hostname or ""
    except ValueError:
        parts, host = None, ""
    video_id = ""
    if parts and parts.scheme.lower() in ("http", "https"):
        path = parts.path.strip("/").split("/")
        if host == "youtu.be":
            video_id = path[0]
        elif host in HOSTS and path == ["watch"]:
            video_id = parse_qs(parts.query).get("v", [""])[0]
        elif host in HOSTS and len(path) == 2 and path[0] in ("shorts", "live", "embed"):
            video_id = path[1]
    if not VIDEO_ID.fullmatch(video_id):
        raise YoutubeError("유튜브 영상 링크만 사용할 수 있습니다. 예: https://www.youtube.com/watch?v=...")
    return f"https://www.youtube.com/watch?v={video_id}"


def download(value: str, folder: Path, report: Callable[[float], None] = lambda fraction: None) -> Download:
    """영상을 folder에 내려받습니다. report에는 받은 비율(0~1)을 넘깁니다. report가 낸 예외는 그대로 전달됩니다.

    영상과 소리를 합치지 않고 따로 받습니다. 합치려면 ffmpeg가 따로 설치되어 있어야 하기 때문입니다.
    """
    url = video_url(value)
    from yt_dlp import YoutubeDL  # 불러오는 데 오래 걸려 필요할 때만
    from yt_dlp.utils import YoutubeDLError

    def progress(status: dict) -> None:
        size = status.get("total_bytes") or status.get("total_bytes_estimate")
        # 소리 파일은 작으므로 영상이 받아진 비율만 알린다
        if size and status.get("info_dict", {}).get("vcodec") != "none":
            report(min(1.0, status.get("downloaded_bytes", 0) / size))

    options = {
        # 글자가 또렷해야 하므로 1080p까지. avc1은 OpenCV가 어디서나 읽을 수 있는 형식
        "format": "bv[height<=1080][vcodec^=avc1][protocol=https],ba[ext=m4a][protocol=https]",
        "outtmpl": str(folder / "%(vcodec.:4)s.%(format_id)s.%(ext)s"),
        "fixup": "never",
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "progress_hooks": [progress],
    }
    for attempt in range(RETRIES + 1):
        try:
            with YoutubeDL(options) as ydl:
                info = ydl.extract_info(url, download=False, process=False)
                if info.get("is_live"):
                    raise YoutubeError("진행 중인 실시간 방송은 지원하지 않습니다.")
                ydl.process_ie_result(info, download=True)
            break
        except YoutubeDLError as e:
            # 유튜브가 가끔 403으로 거절한다. 영상 정보를 새로 읽어 다른 주소를 받으면 대개 된다
            if "HTTP Error 403" not in str(e) or attempt == RETRIES:
                raise YoutubeError(f"유튜브 영상을 받을 수 없습니다: {e}") from e
            time.sleep(RETRY_WAIT * (attempt + 1))
    files = [p for p in folder.iterdir() if p.suffix != ".part"]
    video = next((p for p in files if not p.name.startswith("none.")), None)
    if video is None:
        raise YoutubeError("유튜브 영상을 받을 수 없습니다.")
    audio = next((p for p in files if p.name.startswith("none.")), video)
    return Download(video, audio, info.get("title") or url)
