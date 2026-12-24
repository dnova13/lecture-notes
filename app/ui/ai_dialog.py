"""요약에 쓸 AI를 추가하고, 확인하고, 삭제하는 창."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from PySide6.QtWidgets import (QComboBox, QDialog, QFormLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QMessageBox, QPushButton, QVBoxLayout, QWidget)

from app.ai import AI, AIError
from app.ui.jobs import Job

ACCESS = {"subscription": "구독 CLI", "api": "API", "local": "로컬·다른 서버"}
KEY_ENV = {"claude_api": "ANTHROPIC_API_KEY", "openai_api": "OPENAI_API_KEY", "gemini_api": "GEMINI_API_KEY"}
CLI_HELP = {
    "claude_cli": "Claude Code를 설치하고 터미널에서 claude auth login으로 로그인하면 씁니다.",
    "codex_cli": "Codex CLI를 설치하고 터미널에서 codex login으로 로그인하면 씁니다.",
    "antigravity_cli": "Antigravity CLI(agy)를 설치하고 터미널에서 agy login으로 로그인하면 씁니다.",
}


class AIDialog(QDialog):
    def __init__(self, notes_db: Path, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle("AI 설정")
        self.resize(560, 560)
        self._db = notes_db
        self._ai = AI(notes_db)
        self._job: Job | None = None

        self.list = QListWidget()
        self.list.currentRowChanged.connect(lambda _: self._update_buttons())
        self.check_button = QPushButton("연결 확인")
        self.check_button.clicked.connect(self._check)
        self.delete_button = QPushButton("삭제")
        self.delete_button.clicked.connect(self._delete)
        row = QHBoxLayout()
        row.addWidget(self.check_button)
        row.addStretch()
        row.addWidget(self.delete_button)

        self.adapter = QComboBox()
        for info in self._ai.service.adapters():
            self.adapter.addItem(f"{ACCESS[info.access]} - {info.label}", info)
        self.adapter.currentIndexChanged.connect(lambda _: self._adapter_changed())
        self.url = QLineEdit()
        self.key = QLineEdit()
        self.key.setEchoMode(QLineEdit.EchoMode.Password)
        self.key.setPlaceholderText("필요한 서버만")
        self.model = QComboBox(editable=True)
        self.models_button = QPushButton("목록 불러오기")
        self.models_button.clicked.connect(self._load_models)
        self.name = QLineEdit()
        self.help = QLabel()
        self.help.setWordWrap(True)
        self.add_button = QPushButton("추가")
        self.add_button.clicked.connect(self._add)
        model_row = QHBoxLayout()
        model_row.addWidget(self.model, 1)
        model_row.addWidget(self.models_button)
        box = QGroupBox("AI 추가")
        self.form = QFormLayout(box)
        self.form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self.form.addRow("연결 방식", self.adapter)
        self.form.addRow("서버 주소", self.url)
        self.form.addRow("서버 API 키", self.key)
        self.form.addRow("모델", model_row)
        self.form.addRow("이름", self.name)
        self.form.addRow(self.help)
        self.form.addRow(self.add_button)

        self.status = QLabel()
        self.status.setWordWrap(True)
        close = QPushButton("닫기")
        close.clicked.connect(self.accept)
        bottom = QHBoxLayout()
        bottom.addWidget(self.status, 1)
        bottom.addWidget(close)
        layout = QVBoxLayout(self)
        layout.addWidget(self.list, 1)
        layout.addLayout(row)
        layout.addWidget(box)
        layout.addLayout(bottom)
        self._reload()
        self._adapter_changed()

    def _reload(self) -> None:
        self.models = self._ai.models()
        self.list.clear()
        for model in self.models:
            info = self._ai.service.adapter_info(model.adapter)
            self.list.addItem(f"{model.name}  ·  {model.model or 'CLI 기본 모델'}  ·  {info.label}")
        self._update_buttons()

    def _update_buttons(self) -> None:
        idle = self._job is None
        chosen = self.list.currentRow() >= 0
        self.check_button.setEnabled(idle and chosen)
        self.delete_button.setEnabled(idle and chosen)
        self.models_button.setEnabled(idle)
        self.add_button.setEnabled(idle)
        self.adapter.setEnabled(idle)

    def _adapter_changed(self) -> None:
        info = self.adapter.currentData()
        local = info.access == "local"
        self.form.setRowVisible(self.url, local)
        self.form.setRowVisible(self.key, local)
        self.url.setText(info.default_url or "")
        self.key.clear()
        self.model.clear()
        self.model.addItems(self._ai.service.known_models(info.adapter))
        self.model.lineEdit().setPlaceholderText("비우면 CLI 기본 모델" if info.access == "subscription" else "모델명")
        if info.access == "subscription":
            self.model.setCurrentIndex(-1)
        if local:
            self.help.setText("서버를 켜 둔 상태에서 목록을 불러오십시오. 이 앱은 AI 서버나 모델을 설치하지 않습니다. "
                              "서버 API 키는 이 컴퓨터의 앱 기록 폴더에 저장됩니다.")
        elif info.access == "api":
            self.help.setText(f"환경변수 {KEY_ENV[info.adapter]}에 키를 설정하고 앱을 다시 켜면 씁니다. "
                              "키는 앱에 저장하지 않으며, 사용량만큼 요금이 나옵니다.")
        else:
            self.help.setText(CLI_HELP[info.adapter])

    def _run(self, message: str, work: Callable, done: Callable) -> None:
        self._job = Job(work, self)
        self._job.done.connect(lambda result: self._finish(lambda: done(result)))
        self._job.failed.connect(lambda error: self._finish(lambda: self.status.setText(error)))
        self._job.cancelled.connect(lambda: self._finish(lambda: None))
        self.status.setText(message)
        self._update_buttons()
        self._job.start()

    def _finish(self, then: Callable) -> None:
        self._job.deleteLater()
        self._job = None
        self._update_buttons()
        then()

    def _load_models(self) -> None:
        info, url, key = self.adapter.currentData(), self.url.text().strip(), self.key.text().strip()
        if info.access != "local":
            url = key = ""

        def show(names: list[str]) -> None:
            self.model.clear()
            self.model.addItems(names)
            self.status.setText(f"모델 {len(names)}개를 불러왔습니다.")

        self._run("모델 목록을 불러오는 중", lambda _, cancel: AI(self._db).list_models(info.adapter, url, key, cancel), show)

    def _add(self) -> None:
        info = self.adapter.currentData()
        model = self.model.currentText().strip()
        local = info.access == "local"
        url = self.url.text().strip() if local else ""
        try:
            added = self._ai.add(self.name.text().strip() or f"{info.label} {model}".strip(), info.adapter, model,
                                 "" if url == info.default_url else url, self.key.text().strip() if local else "")
        except AIError as e:
            self.status.setText(str(e))
            return
        self.name.clear()
        self.key.clear()
        self._reload()
        self.list.setCurrentRow(len(self.models) - 1)
        self.status.setText(f"추가했습니다: {added.name}")

    def _check(self) -> None:
        model = self.models[self.list.currentRow()]
        self._run(f"{model.name} 확인하는 중", lambda _, cancel: AI(self._db).check(model.id, cancel),
                  lambda _: self.status.setText(f"{model.name}: 연결할 수 있습니다."))

    def _delete(self) -> None:
        model = self.models[self.list.currentRow()]
        answer = QMessageBox.question(self, "삭제", f"'{model.name}' 연결을 삭제할까요?")
        if answer == QMessageBox.StandardButton.Yes:
            self._ai.delete(model.id)
            self._reload()

    def done(self, result: int) -> None:
        if self._job:  # 확인하던 CLI를 끝내고 닫는다
            self._job.cancel()
            self._job.wait(5)
        super().done(result)
