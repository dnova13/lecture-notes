"""처리하거나 녹화하는 동안 컴퓨터가 잠들지 않게 하기."""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager


@contextmanager
def keep_awake() -> Iterator[None]:
    """화면은 꺼질 수 있지만 컴퓨터는 잠들지 않습니다. 뚜껑을 닫으면 막을 수 없습니다."""
    if sys.platform == "darwin":
        # -w: 이 프로그램이 갑자기 꺼져도 caffeinate가 함께 끝난다
        process = subprocess.Popen(["/usr/bin/caffeinate", "-i", "-w", str(os.getpid())])
        try:
            yield
        finally:
            process.terminate()
            process.wait()
    elif sys.platform == "win32":
        import ctypes

        continuous, system_required = 0x80000000, 0x00000001
        ctypes.windll.kernel32.SetThreadExecutionState(ctypes.c_uint(continuous | system_required))
        try:
            yield
        finally:
            ctypes.windll.kernel32.SetThreadExecutionState(ctypes.c_uint(continuous))
    else:
        yield
