# 설치 파일 설정. 실행: uv run pyinstaller packaging/lecture-notes.spec --noconfirm
import _ssl
import platform
import sys
import sysconfig
from importlib.metadata import distributions
from pathlib import Path

from PyInstaller.depend.bindepend import get_imports
from PyInstaller.utils.hooks import collect_all, copy_metadata

ROOT = Path(SPECPATH).parent
VERSION = "0.2.0"
datas, binaries, hidden = [], [], []

# 실행 중에 이름으로 불러오는 모듈과 자료 파일이 많아 통째로 넣는다
for package in ("paddle", "paddleocr", "paddlex", "faster_whisper", "local_ocr", "pyclipper", "shapely"):
    d, b, h = collect_all(package, filter_submodules=lambda name: ".tests" not in name)
    datas, binaries, hidden = datas + d, binaries + b, hidden + h

# paddlex는 필요한 패키지가 있는지를 설치 정보로 확인하므로 설치 정보를 모두 넣는다
for dist in distributions():
    try:
        datas += copy_metadata(dist.metadata["Name"])
    except Exception:
        pass

if sys.platform == "darwin":
    hidden += ["app.sources.mac", "ScreenCaptureKit", "CoreMedia", "Quartz", "dispatch"]
elif sys.platform == "win32":
    hidden += ["app.sources.windows"]
    for package in ("windows_capture", "soundcard"):
        d, b, h = collect_all(package)
        datas, binaries, hidden = datas + d, binaries + b, hidden + h

analysis = Analysis(
    [str(ROOT / "packaging" / "start.py")],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hidden,
    excludes=["tkinter", "pytest", "PyInstaller", "IPython", "matplotlib.tests"],
)

if sys.platform == "darwin" and getattr(_ssl, "__file__", None):
    # OpenCV에 든 예전 OpenSSL이 파이썬의 것을 가리면 앱에서 인터넷을 쓸 수 없다. 같은 자리에 파이썬의 것을 넣는다
    newer = {Path(path).name: path for _, path in get_imports(_ssl.__file__) if path}
    analysis.binaries = [
        (dest, newer.get(Path(dest).name, src) if kind == "BINARY" else src, kind)
        for dest, src, kind in analysis.binaries
    ]
pyz = PYZ(analysis.pure)
exe = EXE(pyz, analysis.scripts, exclude_binaries=True, name="Lecture Notes", console=False)
collected = COLLECT(exe, analysis.binaries, analysis.datas, name="Lecture Notes")
if sys.platform == "darwin":
    # 빌드에 쓴 파이썬보다 낮은 맥에서는 실행되지 않으므로 그 버전을 최소 버전으로 적는다
    MACOS = max("14.0", str(sysconfig.get_config_var("MACOSX_DEPLOYMENT_TARGET") or platform.mac_ver()[0]),
                key=lambda v: [int(n) for n in v.split(".")])
    app = BUNDLE(
        collected,
        name="Lecture Notes.app",
        bundle_identifier="io.github.lecture-notes",
        version=VERSION,
        info_plist={
            "CFBundleDevelopmentRegion": "ko",
            "LSMinimumSystemVersion": MACOS,
            "NSHighResolutionCapable": True,
            "NSScreenCaptureUsageDescription": "강의 화면의 코드와 글자를 노트로 만들기 위해 화면을 읽습니다.",
            "NSAudioCaptureUsageDescription": "강의 설명을 받아쓰기 위해 컴퓨터에서 나는 소리를 듣습니다.",
        },
    )
