"""기록 파일 위치."""

from __future__ import annotations

import os
import sys
from pathlib import Path


def default_db() -> Path:
    """설치한 앱은 사용자 폴더에, 소스에서 실행하면 프로젝트의 data 폴더에 기록합니다."""
    if not getattr(sys, "frozen", False):
        return Path(__file__).resolve().parent.parent / "data" / "notes.db"
    if sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    elif sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    else:
        base = Path.home() / ".local" / "share"
    return base / "Lecture Notes" / "notes.db"
