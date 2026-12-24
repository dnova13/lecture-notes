"""녹화할 화면을 고르는 창과 영역 선택."""

from __future__ import annotations

from PySide6.QtCore import QPoint, QRect, Qt, Signal
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                               QVBoxLayout, QWidget)

from app.sources.live import Target

Region = tuple[float, float, float, float]


class TargetDialog(QDialog):
    """화면이나 창을 고릅니다."""

    def __init__(self, targets: list[Target], title: str, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle("녹화 시작")
        self.resize(460, 420)
        self.name = QLineEdit(title)
        self.list = QListWidget()
        for target in targets:
            item = QListWidgetItem(target.name)
            item.setData(Qt.ItemDataRole.UserRole, target)
            self.list.addItem(item)
        self.list.setCurrentRow(0)
        self.region = QCheckBox("화면의 일부만 드래그로 지정")
        self.hint = QLabel("창을 고르면 녹화하는 동안 다른 창으로 완전히 가리거나 최소화하지 마세요. "
                           "가려진 창은 화면이 갱신되지 않아 내용이 빠집니다.")
        self.hint.setWordWrap(True)
        self.list.currentItemChanged.connect(lambda *_: self._update())
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.ok = buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.ok.setText("녹화 시작")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("취소")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        for widget in (QLabel("제목"), self.name, QLabel("녹화할 화면이나 창"), self.list, self.region, self.hint, buttons):
            layout.addWidget(widget)
        self._update()

    @property
    def target(self) -> Target | None:
        item = self.list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def _update(self) -> None:
        target = self.target
        self.ok.setEnabled(target is not None)
        whole = target is not None and target.kind == "display"
        self.region.setEnabled(whole)
        self.hint.setVisible(target is not None and not whole)
        if not whole:
            self.region.setChecked(False)


class RegionPicker(QWidget):
    """화면 전체를 어둡게 덮고 드래그로 영역을 받습니다. Esc로 취소합니다."""

    picked = Signal(object)  # Region 또는 None

    def __init__(self, target: Target):
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.Tool)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setGeometry(screen_of(target).geometry())
        self._start: QPoint | None = None
        self._rect = QRect()
        self._sent = False

    def mousePressEvent(self, event) -> None:
        self._start = event.position().toPoint()
        self._rect = QRect(self._start, self._start)

    def mouseMoveEvent(self, event) -> None:
        if self._start is not None:
            self._rect = QRect(self._start, event.position().toPoint()).normalized().intersected(self.rect())
            self.update()

    def mouseReleaseEvent(self, event) -> None:
        if self._rect.width() >= 50 and self._rect.height() >= 50:  # 실수로 누른 것은 무시
            self._finish(fraction_of(self._rect, self.rect()))
        self._start = None

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self._finish(None)

    def closeEvent(self, event) -> None:
        self._send(None)

    def _finish(self, region: Region | None) -> None:
        self._send(region)
        self.close()

    def _send(self, region: Region | None) -> None:
        if not self._sent:
            self._sent = True
            self.picked.emit(region)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(0, 0, 0, 110))
        if not self._rect.isEmpty():
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
            # 완전히 투명하면 마우스가 뒤 창으로 빠져나가므로 아주 옅게 칠한다
            painter.fillRect(self._rect, QColor(0, 0, 0, 1))
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
            painter.setPen(QPen(QColor(80, 160, 255), 2))
            painter.drawRect(self._rect)
        else:
            painter.setPen(QColor("white"))
            font = painter.font()
            font.setPointSize(20)
            painter.setFont(font)
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter,
                             "코드나 슬라이드가 나오는 부분을 드래그하세요 (취소: Esc)")


def screen_of(target: Target):
    """target과 같은 화면. 윈도우는 배율 때문에 크기가 달라 위치가 가장 가까운 화면을 고릅니다."""
    screens = QGuiApplication.screens()
    return min(screens, key=lambda s: abs(s.geometry().x() - target.x) + abs(s.geometry().y() - target.y))


def fraction_of(rect: QRect, whole: QRect) -> Region:
    return (rect.x() / whole.width(), rect.y() / whole.height(),
            rect.width() / whole.width(), rect.height() / whole.height())
