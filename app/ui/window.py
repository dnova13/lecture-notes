"""메인 창: 강의 목록, 노트 보기, 영상 처리, 녹화, 요약."""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QSettings, Qt, QTimer
from PySide6.QtGui import QFont, QFontDatabase
from PySide6.QtWidgets import (QComboBox, QFileDialog, QHBoxLayout, QInputDialog, QLabel, QListWidget,
                               QListWidgetItem, QMainWindow, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton,
                               QSplitter, QTabWidget, QTextBrowser, QVBoxLayout, QWidget)

from app import notes
from app.ai import AI, describe
from app.pipeline import Cancelled, Options, process
from app.recorder import Recorder
from app.sources.live import CaptureError, Target, list_targets, open_source
from app.sources.youtube import YoutubeError, video_url
from app.store import Store
from app.summarize import summarize
from app.ui.ai_dialog import AIDialog
from app.ui.dialogs import RegionPicker, TargetDialog
from app.ui.jobs import Job

VIDEO_FILES = "동영상 (*.mp4 *.mov *.m4v *.mkv *.webm *.avi);;모든 파일 (*)"
LANGUAGES = [("한국어 강의", "ko"), ("영어 강의", "en"), ("언어 자동", None)]


class MainWindow(QMainWindow):
    def __init__(self, db: Path):
        super().__init__()
        self._db = db
        self._job: Job | None = None
        self._recorder: Recorder | None = None
        self._picker: RegionPicker | None = None
        self._settings = QSettings("Lecture Notes", "Lecture Notes")
        self.setWindowTitle("Lecture Notes")
        self.resize(1080, 720)

        self.open_button = QPushButton("영상 파일 열기")
        self.link_button = QPushButton("유튜브 링크")
        self.record_button = QPushButton("녹화 시작")
        self.language = QComboBox()
        for label, code in LANGUAGES:
            self.language.addItem(label, code)
        self.language.setCurrentIndex(int(self._settings.value("language", 0)))
        self.language.currentIndexChanged.connect(lambda i: self._settings.setValue("language", i))
        self.open_button.clicked.connect(self._open_file)
        self.link_button.clicked.connect(self._open_link)
        self.record_button.clicked.connect(self._toggle_recording)
        top = QHBoxLayout()
        for widget in (self.open_button, self.link_button, self.record_button):
            top.addWidget(widget)
        top.addStretch()
        top.addWidget(self.language)

        self.list = QListWidget()
        self.list.currentItemChanged.connect(lambda *_: self._show_current())
        self.note = QTextBrowser()
        self.note.setOpenLinks(False)
        self.log = QPlainTextEdit(readOnly=True)
        self.log.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        self.log.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.tabs = QTabWidget()
        self.tabs.addTab(self.note, "노트")
        self.tabs.addTab(self.log, "시간별 기록")

        self.summary_button = QPushButton("요약하기")
        self.ai = QComboBox()
        self.ai.currentIndexChanged.connect(lambda _: self._ai_changed())
        self.ai_button = QPushButton("AI 설정")
        self.ai_button.clicked.connect(self._set_ai)
        self.export_button = QPushButton("마크다운으로 저장")
        self.delete_button = QPushButton("삭제")
        self.summary_button.clicked.connect(self._summarize)
        self.export_button.clicked.connect(self._export)
        self.delete_button.clicked.connect(self._delete)
        actions = QHBoxLayout()
        actions.addWidget(self.ai)
        actions.addWidget(self.summary_button)
        actions.addWidget(self.ai_button)
        actions.addSpacing(16)
        actions.addWidget(self.export_button)
        actions.addStretch()
        actions.addWidget(self.delete_button)
        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.addWidget(self.tabs)
        right_layout.addLayout(actions)
        splitter = QSplitter()
        splitter.addWidget(self.list)
        splitter.addWidget(right)
        splitter.setSizes([260, 820])
        splitter.setChildrenCollapsible(False)

        self.message = QLabel("영상 파일이나 유튜브 링크를 넣거나 녹화를 시작하세요.")
        self.message.setWordWrap(True)
        self.progress = QProgressBar()
        self.progress.setFixedWidth(240)
        self.progress.hide()
        self.cancel_button = QPushButton("멈추기")
        self.cancel_button.clicked.connect(self._cancel)
        self.cancel_button.hide()
        bottom = QHBoxLayout()
        bottom.addWidget(self.message, 1)
        bottom.addWidget(self.progress)
        bottom.addWidget(self.cancel_button)

        central = QWidget()
        layout = QVBoxLayout(central)
        layout.addLayout(top)
        layout.addWidget(splitter, 1)
        layout.addLayout(bottom)
        self.setCentralWidget(central)

        self._timer = QTimer(self, interval=500)
        self._timer.timeout.connect(self._update_recording)
        self._load_ai()
        self._reload()

    # 목록과 보기

    def _reload(self, select: int | None = None) -> None:
        select = select or self._current_id()
        with Store(self._db) as store:
            rows = store.lectures()
        self.list.blockSignals(True)
        self.list.clear()
        for row in rows:
            item = QListWidgetItem(row["title"] + ("" if row["finished_at"] else " (미완료)"))
            item.setData(Qt.ItemDataRole.UserRole, row["id"])
            self.list.addItem(item)
            if row["id"] == select:
                self.list.setCurrentItem(item)
        if self.list.currentRow() < 0 and rows:
            self.list.setCurrentRow(0)
        self.list.blockSignals(False)
        self._show_current()

    def _current_id(self) -> int | None:
        item = self.list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def _load(self) -> notes.Notes | None:
        lecture_id = self._current_id()
        if lecture_id is None:
            return None
        with Store(self._db) as store:
            return notes.load(store, lecture_id)

    def _show_current(self) -> None:
        found = self._load()
        self.note.setMarkdown(notes.markdown(found) if found else "")
        self._style_code()
        self.log.setPlainText(notes.timeline(found) if found else "")
        self._update_buttons()

    def _style_code(self) -> None:
        """코드가 창 너비에서 접히면 들여쓰기를 알아볼 수 없어 고정폭 글꼴로 접지 않고 보여줍니다."""
        family = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont).family()
        block = self.note.document().begin()
        cursor = self.note.textCursor()
        shade = self.palette().text().color()
        shade.setAlpha(24)  # 밝은 화면과 어두운 화면 모두에서 옅게
        cursor.beginEditBlock()
        while block.isValid():
            if block.blockFormat().hasProperty(block.blockFormat().Property.BlockCodeFence):
                form = block.blockFormat()
                form.setNonBreakableLines(True)
                form.setBackground(shade)
                cursor.setPosition(block.position())
                cursor.setBlockFormat(form)
                cursor.movePosition(cursor.MoveOperation.EndOfBlock, cursor.MoveMode.KeepAnchor)
                text = cursor.charFormat()
                text.setFontFamilies([family])
                text.setFontStyleHint(QFont.StyleHint.Monospace)
                cursor.mergeCharFormat(text)
            block = block.next()
        cursor.endEditBlock()

    def _update_buttons(self) -> None:
        busy = self._job is not None
        recording = self._recorder is not None
        has = self._current_id() is not None
        for button in (self.open_button, self.link_button):
            button.setEnabled(not busy and not recording)
        self.language.setEnabled(not busy and not recording)
        self.record_button.setEnabled(not busy or (recording and not self._recorder.status.stopping))
        self.record_button.setText("녹화 정지" if recording else "녹화 시작")
        self.summary_button.setEnabled(has and self.ai.count() > 0 and not busy and not recording)
        self.ai.setEnabled(not busy)
        self.ai_button.setEnabled(not busy)
        self.delete_button.setEnabled(has and not busy and not recording)
        self.export_button.setEnabled(has)

    # 오래 걸리는 일

    def _run(self, work, on_done, message: str, cancellable: bool = True) -> None:
        job = Job(work, self)
        self._job = job
        job.progress.connect(self._show_progress)
        job.done.connect(lambda result: self._finish(on_done, result))
        job.failed.connect(self._failed)
        job.cancelled.connect(lambda: self._finish(lambda _: self.message.setText("멈췄습니다."), None))
        self._show_progress(message, -1)
        self.cancel_button.setVisible(cancellable)
        self.cancel_button.setEnabled(True)
        self._update_buttons()
        job.start()

    def _show_progress(self, message: str, fraction: float) -> None:
        self.message.setText(message)
        self.progress.show()
        self.progress.setRange(0, 0 if fraction < 0 else 100)
        self.progress.setValue(round(max(0.0, fraction) * 100))

    def _finish(self, on_done, result) -> None:
        self._job.deleteLater()
        self._job = None
        if self._recorder and self._recorder.status.stopping:
            self._recorder = None
        self.progress.hide()
        self.cancel_button.hide()
        self._reload()
        on_done(result)

    def _failed(self, message: str) -> None:
        self._finish(lambda _: self.message.setText("오류로 멈췄습니다."), None)
        QMessageBox.warning(self, "오류", message)

    def _cancel(self) -> None:
        if self._job:
            self._job.cancel()
            self.cancel_button.setEnabled(False)
            self.message.setText("지금 하던 일까지만 하고 멈춥니다...")

    # 영상 파일과 유튜브

    def _options(self) -> Options:
        return Options(language=self.language.currentData())

    def _open_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "영상 파일 열기", self._settings.value("folder", ""), VIDEO_FILES)
        if path:
            self._settings.setValue("folder", str(Path(path).parent))
            self._process(path)

    def _open_link(self) -> None:
        link, ok = QInputDialog.getText(self, "유튜브 링크", "영상 링크를 붙여 넣으세요. 허락된 영상에만 사용하세요.")
        if not ok or not link.strip():
            return
        try:
            self._process(video_url(link))
        except YoutubeError as e:
            QMessageBox.warning(self, "유튜브 링크", str(e))

    def _process(self, source: str) -> None:
        options = self._options()
        self._run(lambda report, cancel: process(self._db, source, options, report, cancel),
                  self._processed, "준비하는 중")

    def _processed(self, lecture_id: int) -> None:
        self._reload(lecture_id)
        self.message.setText("처리를 마쳤습니다.")

    # 녹화

    def _toggle_recording(self) -> None:
        if self._recorder:
            self._stop_recording()
            return
        try:
            targets = list_targets()
        except CaptureError as e:
            QMessageBox.information(self, "녹화", str(e))
            return
        dialog = TargetDialog(targets, f"강의 {datetime.now():%Y-%m-%d %H:%M}", self)
        if not dialog.exec():
            return
        title = dialog.name.text().strip() or "제목 없는 강의"
        if not dialog.region.isChecked():
            self._record(dialog.target, None, title)
            return
        target = dialog.target
        self.showMinimized()
        self._picker = RegionPicker(target)
        self._picker.picked.connect(lambda region: self._region_picked(target, region, title))
        self._picker.show()
        self._picker.activateWindow()

    def _region_picked(self, target: Target, region, title: str) -> None:
        self._picker = None
        self.showNormal()
        if region:
            self._record(target, region, title)

    def _record(self, target: Target, region, title: str) -> None:
        recorder = Recorder(self._db, title, open_source(target, region), self._options(), self._recording_error)
        try:
            recorder.start()
        except CaptureError as e:
            QMessageBox.warning(self, "녹화", str(e))
            return
        self._recorder = recorder
        self._recording_note = ""
        self._timer.start()
        self._reload(recorder.lecture_id)
        self._update_recording()

    def _recording_error(self, message: str) -> None:
        self._recording_note = message  # 캡처 스레드에서 불리므로 글자만 남기고 타이머가 보여준다

    def _update_recording(self) -> None:
        status = self._recorder.status
        text = f"녹화 중 {notes.clock(status.seconds)} · 읽은 장면 {status.scenes}개 · 기다리는 장면 {status.waiting}개"
        if self._recording_note:
            text += f" · {self._recording_note}"
        self.message.setText(text)

    def _stop_recording(self) -> None:
        self._timer.stop()
        recorder = self._recorder

        def finish(report, _cancel):
            recorder.stop()
            total = recorder.status.waiting
            while not recorder.wait(0.5):
                left = recorder.status.waiting
                total = max(total, left)
                report(f"녹화를 마치고 남은 장면 {left}개를 정리하는 중", 1 - left / total if total else None)
            return recorder.lecture_id

        self._run(finish, self._recorded, "녹화를 멈추는 중", cancellable=False)
        self.record_button.setEnabled(False)

    def _recorded(self, lecture_id: int) -> None:
        self._processed(lecture_id)
        if self._recording_note:
            self.message.setText(f"처리를 마쳤습니다. {self._recording_note}")

    # 요약, 저장, 삭제

    def _load_ai(self) -> None:
        chosen = self._settings.value("ai", "")
        ai = AI(self._db)
        self.ai.blockSignals(True)
        self.ai.clear()
        for model in ai.models():
            self.ai.addItem(model.name, model)
            self.ai.setItemData(self.ai.count() - 1, describe(ai, model), Qt.ItemDataRole.ToolTipRole)
            if model.id == chosen:
                self.ai.setCurrentIndex(self.ai.count() - 1)
        self.ai.blockSignals(False)
        self._ai_changed()

    def _ai_changed(self) -> None:
        if model := self.ai.currentData():
            self._settings.setValue("ai", model.id)
        self.ai.setToolTip(self.ai.currentData(Qt.ItemDataRole.ToolTipRole) or "")

    def _set_ai(self) -> None:
        AIDialog(self._db, self).exec()
        self._load_ai()
        self._update_buttons()

    def _summarize(self) -> None:
        found, lecture_id, model = self._load(), self._current_id(), self.ai.currentData()
        if found is None or model is None:
            return

        def work(report, cancel):
            def step(done: int, total: int) -> None:
                if cancel.is_set():
                    raise Cancelled
                report(f"요약하는 중: {model.name}", done / total)

            ai = AI(self._db)
            result = summarize(found, lambda prompt: ai.ask(model.id, prompt, cancel), step)
            with Store(self._db) as store:
                store.save_summary(lecture_id, model.name, result)
            return lecture_id

        self._run(work, self._summarized, f"요약하는 중: {model.name}. {self.ai.toolTip()}")

    def _summarized(self, lecture_id: int) -> None:
        self._reload(lecture_id)
        self.message.setText("요약을 마쳤습니다.")

    def _export(self) -> None:
        found = self._load()
        if found is None:
            return
        name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", found.title).strip(" .") or "강의"
        path, _ = QFileDialog.getSaveFileName(self, "마크다운으로 저장", f"{name}.md", "마크다운 (*.md)")
        if not path:
            return
        try:
            Path(path).write_text(notes.markdown(found), encoding="utf-8")
        except OSError as e:
            QMessageBox.warning(self, "저장", f"저장할 수 없습니다: {e}")
            return
        self.message.setText(f"저장했습니다: {path}")

    def _delete(self) -> None:
        item = self.list.currentItem()
        answer = QMessageBox.question(self, "삭제", f"'{item.text()}' 기록을 삭제할까요? 되돌릴 수 없습니다.")
        if answer == QMessageBox.StandardButton.Yes:
            with Store(self._db) as store:
                store.delete_lecture(self._current_id())
            self._reload()

    def closeEvent(self, event) -> None:
        if self._recorder or self._job:
            answer = QMessageBox.question(self, "종료", "아직 처리하는 중입니다. 끝내면 남은 처리는 하지 않습니다. 끝낼까요?")
            if answer != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
        if self._job:
            self._job.cancel()
        if self._recorder:
            self._recorder.abort()
        if self._job:
            self._job.wait(15)
        event.accept()
