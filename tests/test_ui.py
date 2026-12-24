import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QRect, QSettings
from PySide6.QtWidgets import QApplication, QMessageBox

from app import recorder
from app.layout import Box
from app.sources.live import Target
from app.store import Store
from app.stt import Speech
from app.ui import window as ui
from app.ui.dialogs import TargetDialog, fraction_of
from tests.synth import slide
from tests.test_recorder import FakeSource


@pytest.fixture(scope="session")
def qt():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def window(qt, tmp_path, monkeypatch):
    db = tmp_path / "notes.db"
    with Store(db) as store:
        lecture_id = store.add_lecture("파이썬 강의")
        store.add_scene(lecture_id, 0, 1, [Box("def f():", 0.9, 0, 0, 80, 20), Box("return 1", 0.9, 40, 30, 120, 50)], 0)
        store.add_speeches(lecture_id, [Speech(0, 2, "함수를 만듭니다.")])
        store.finish_lecture(lecture_id)
    monkeypatch.setattr(ui, "QSettings", lambda *_: QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat))
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a: warnings.append(a[2]))
    monkeypatch.setattr(QMessageBox, "question", lambda *a: QMessageBox.StandardButton.Yes)
    window = ui.MainWindow(db)
    window.warnings = warnings
    window.show()
    yield window
    window.close()


def spin(qt, until, timeout=15):
    end = time.monotonic() + timeout
    while not until():
        assert time.monotonic() < end, "시간 초과"
        qt.processEvents()
        time.sleep(0.01)


def test_shows_note(window):
    assert window.list.count() == 1
    assert "    return 1" in window.note.toPlainText()
    assert "함수를 만듭니다." in window.log.toPlainText()
    assert window.export_button.isEnabled()


def test_process_reports_and_selects_result(qt, window, monkeypatch):
    def fake(db, source, options, report, cancel):
        report("읽는 중", 0.5)
        with Store(db) as store:
            lecture_id = store.add_lecture(source)
            store.finish_lecture(lecture_id)
        return lecture_id

    monkeypatch.setattr(ui, "process", fake)
    window._process("새 강의")
    assert not window.open_button.isEnabled()
    spin(qt, lambda: window._job is None)
    assert window.list.currentItem().text() == "새 강의"
    assert window.open_button.isEnabled() and window.progress.isHidden()


def test_error_is_shown(qt, window, monkeypatch):
    def broken(*_):
        raise RuntimeError("열 수 없는 영상")

    monkeypatch.setattr(ui, "process", broken)
    window._process("x")
    spin(qt, lambda: window._job is None)
    assert window.warnings == ["열 수 없는 영상"]


def test_recording_from_start_to_note(qt, window, monkeypatch):
    class Reader:
        def __init__(self, options):
            pass

        def read(self, scene):
            return [Box("live slide", 0.9, 0, 0, 100, 20)]

    source = FakeSource()
    monkeypatch.setattr(recorder, "SceneReader", Reader)
    monkeypatch.setattr(ui, "open_source", lambda target, region: source)
    window._record(Target("display", 1, "화면"), None, "실시간 강의")
    source.on_frame(slide("A"))
    assert window.record_button.text() == "녹화 정지" and not window.open_button.isEnabled()
    spin(qt, lambda: window._recorder.status.scenes == 1)
    window.record_button.click()
    spin(qt, lambda: window._job is None)
    assert window._recorder is None and window.record_button.text() == "녹화 시작"
    assert window.record_button.isEnabled()
    assert window.list.currentItem().text() == "실시간 강의"
    assert "live slide" in window.note.toPlainText()


def test_delete(window):
    window.delete_button.click()
    assert window.list.count() == 0
    assert not window.export_button.isEnabled() and not window.delete_button.isEnabled()


def test_region_only_for_displays(qt):
    dialog = TargetDialog([Target("display", 1, "화면 1"), Target("window", 2, "창")], "제목")
    dialog.region.setChecked(True)
    assert dialog.hint.isHidden()
    dialog.list.setCurrentRow(1)
    assert not dialog.hint.isHidden()
    assert not dialog.region.isEnabled() and not dialog.region.isChecked()
    assert fraction_of(QRect(100, 50, 200, 100), QRect(0, 0, 1000, 500)) == (0.1, 0.1, 0.2, 0.2)


def test_summary_uses_chosen_ai(qt, window, monkeypatch):
    asked = []

    def ask(self, model_id, prompt, cancel=None):
        asked.append(model_id)
        return '{"title": "함수", "points": ["함수를 만든다"]}'

    monkeypatch.setattr(ui.AI, "ask", ask)
    with Store(window._db) as store:
        store.add_speeches(1, [Speech(2, 5, "제곱한 값을 리스트에 넣어서 돌려주는 함수입니다.")])
    window.ai.setCurrentIndex(window.ai.findText("GPT (구독 CLI)"))
    window.summary_button.click()
    spin(qt, lambda: window._job is None)
    assert asked == ["gpt-cli", "gpt-cli"]
    assert "함수를 만든다" in window.note.toPlainText()


def test_ai_dialog(qt, window, monkeypatch):
    monkeypatch.setattr(ui.AI, "list_models", lambda self, *a: ["gemma-a", "gemma-b"])
    dialog = ui.AIDialog(window._db, window)
    dialog.adapter.setCurrentIndex(dialog.adapter.findText("API - Claude API"))
    assert not dialog.form.isRowVisible(dialog.key) and "ANTHROPIC_API_KEY" in dialog.help.text()
    dialog.adapter.setCurrentIndex(dialog.adapter.findText("로컬·다른 서버 - 기타 (OpenAI 호환)"))
    assert dialog.form.isRowVisible(dialog.key)
    dialog.models_button.click()
    spin(qt, lambda: dialog._job is None)
    dialog.model.setCurrentText("gemma-b")
    dialog.url.setText("192.168.0.5:8000")
    dialog.add_button.click()
    assert dialog.models[-1].model == "gemma-b" and dialog.models[-1].base_url == "http://192.168.0.5:8000"
    dialog.delete_button.click()
    assert len(dialog.models) == 6
    dialog.accept()
