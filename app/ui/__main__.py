"""데스크톱 앱 시작."""

from __future__ import annotations

import multiprocessing
import os
import sys
from pathlib import Path

from PySide6.QtWidgets import QApplication

from app.paths import default_db
from app.ui.window import MainWindow


def self_test(video: str, output: Path, speech: bool, ask: bool) -> None:
    """설치 파일이 제대로 만들어졌는지 창 없이 확인합니다. 결과나 오류를 output에 씁니다."""
    import tempfile
    import traceback

    from app import notes
    from app.ai import AI, AIError
    from app.pipeline import Options, process
    from app.sources.live import PermissionNeeded, list_targets
    from app.store import Store
    from app.stt import model_ready

    try:
        # 쓸 때 불러오는 것들은 빠져도 드러나지 않으므로 여기서 불러 본다
        import ctranslate2
        import yt_dlp

        model_ready()
        versions = f"ctranslate2 {ctranslate2.__version__}, yt-dlp {yt_dlp.version.__version__}"
        with tempfile.TemporaryDirectory() as folder:
            db = Path(folder) / "notes.db"
            lecture_id = process(db, video, Options(minutes=0.5, speech=speech), lambda *_: None)
            with Store(db) as store:
                text = notes.markdown(notes.load(store, lecture_id))
            ai = AI(db)
            for model in ai.models():
                try:
                    ai.check(model.id)
                    result = ai.ask(model.id, "2+3의 답을 숫자로만 쓰세요.") if ask else "연결할 수 있음"
                except AIError as e:  # CLI가 없는 컴퓨터에서도 나머지는 확인한다
                    result = str(e)
                text += f"\n{model.name}: {result}\n"
        text += f"\n{versions}\n"
        try:
            text += f"\n캡처할 수 있는 화면과 창: {len(list_targets())}개\n"
        except PermissionNeeded:
            text += "\n화면 기록 권한 없음 (캡처 모듈은 불러옴)\n"
        output.write_text(text, encoding="utf-8")
    except Exception:
        output.write_text(traceback.format_exc(), encoding="utf-8")
        sys.exit(1)


def main() -> None:
    multiprocessing.freeze_support()  # 설치한 앱에서 라이브러리가 새 프로세스를 띄울 때 창이 또 열리지 않게 한다
    if getattr(sys, "frozen", False):
        import certifi

        os.environ.setdefault("SSL_CERT_FILE", certifi.where())  # 빌드한 컴퓨터의 인증서 위치는 다른 컴퓨터에 없다
    if len(sys.argv) >= 4 and sys.argv[1] == "--self-test":
        self_test(sys.argv[2], Path(sys.argv[3]), speech="--speech" in sys.argv, ask="--ask" in sys.argv)
        return
    app = QApplication(sys.argv)
    app.setApplicationName("Lecture Notes")
    app.setOrganizationName("Lecture Notes")
    window = MainWindow(default_db())
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
