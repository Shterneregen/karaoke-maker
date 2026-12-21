"""Shared controls for the desktop workflow pages."""
from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QFileDialog, QFormLayout, QGroupBox,
    QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QScrollArea,
    QVBoxLayout, QWidget,
)

AUDIO = "Audio (*.mp3 *.wav *.flac *.m4a *.aac *.ogg *.opus *.webm)"
PROJECT = "Project (karaoke.words.json)"


def button(text, callback, primary=False):
    widget = QPushButton(text)
    widget.clicked.connect(lambda: callback())
    if primary:
        widget.setObjectName("primary")
    return widget


def combo(items, current=None, editable=False):
    box = QComboBox()
    box.setEditable(editable)
    box.addItems([str(item) for item in items])
    if current is not None:
        box.setCurrentText(str(current))
    return box


def check(text, checked=True):
    box = QCheckBox(text)
    box.setChecked(checked)
    return box


def row(*widgets):
    layout = QHBoxLayout()
    for widget in widgets:
        layout.addWidget(widget)
    return layout


def section(title):
    group = QGroupBox(title)
    form = QFormLayout(group)
    form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
    form.setSpacing(9)
    return group, form


def open_local(parent, path):
    if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
        QMessageBox.warning(parent, "Cannot open file", str(path))


class FileEdit(QLineEdit):
    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dropEvent(self, event):
        if event.mimeData().hasUrls():
            url = event.mimeData().urls()[0]
            self.setText(url.toLocalFile() if url.isLocalFile() else url.toString())
            event.acceptProposedAction()
        else:
            super().dropEvent(event)


class FileField(QWidget):
    def __init__(self, hint, filters=AUDIO, paste=False, directory=False):
        super().__init__()
        self.filters = filters
        self.directory = directory
        self.edit = FileEdit(placeholderText=hint)
        self.paste = button("Paste", self.from_clipboard)
        self.paste.setVisible(paste)
        self.browse = button("Browse…", self.choose)
        layout = row(self.edit, self.paste, self.browse)
        layout.setContentsMargins(0, 0, 0, 0)
        self.setLayout(layout)

    def value(self):
        return self.edit.text().strip().strip('"')

    def from_clipboard(self):
        value = QApplication.clipboard().text().strip()
        if value:
            self.edit.setText(value)

    def choose(self):
        if self.directory:
            path = QFileDialog.getExistingDirectory(self, "Output folder", self.value())
        else:
            path, _ = QFileDialog.getOpenFileName(self, "Choose file", "", self.filters + ";;All files (*)")
        if path:
            self.edit.setText(path)


class Page(QScrollArea):
    def __init__(self, title, description):
        super().__init__()
        self.setWidgetResizable(True)
        body = QWidget()
        self.setWidget(body)
        body.setObjectName("workflow")
        self.content = QVBoxLayout(body)
        self.content.setAlignment(Qt.AlignTop)
        self.content.setSpacing(14)
        self.content.addWidget(QLabel(title, objectName="title"))
        self.content.addWidget(QLabel(description, objectName="detail", wordWrap=True))
        self.status = QLabel(wordWrap=True)
        self.status.setTextFormat(Qt.PlainText)
        self.status.setTextInteractionFlags(Qt.TextSelectableByMouse)


def style_tabs(tabs):
    tabs.setStyleSheet("""
            QTabWidget::pane {border:0; border-top:1px solid #343646}
            QTabBar::tab {padding:10px 13px; color:#b9bfd2; background:transparent}
            QTabBar::tab:selected {color:#d7bcff; border-bottom:3px solid #a87aff}
            QTabBar::tab:hover {background:#282434}
        """)
