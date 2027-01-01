"""YouTube connection settings and a non-persistent connection test."""
from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import QLabel, QLineEdit, QSpinBox, QVBoxLayout, QWidget

from karaoke_app.infrastructure import network, youtube_tools
from .forms import button, check, combo, row, section


class NetworkPanel(QWidget):
    def __init__(self, pool, edited):
        super().__init__()
        self.pool = pool
        self.edited = edited
        self.task = None
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        proxy, form = section("YouTube connection")
        layout.addWidget(proxy)
        self.enabled = check("Use a proxy for YouTube", False)
        form.addRow(self.enabled)
        form.addRow(QLabel("Applies to analysis, audio, video, subtitles, public metadata and thumbnails. "
                           "Other services keep their existing settings.", wordWrap=True))
        self.protocol = combo(["SOCKS5", "HTTP"])
        self.host = QLineEdit(placeholderText="127.0.0.1")
        self.port = QSpinBox()
        self.port.setRange(1, 65535)
        self.timeout = QSpinBox()
        self.timeout.setRange(1, 120)
        self.timeout.setSuffix(" s")
        self.dns = check("Resolve destination names through the proxy")
        form.addRow("Protocol", self.protocol)
        form.addRow("Server", row(self.host, QLabel("Port"), self.port))
        form.addRow("Connection timeout", self.timeout)
        form.addRow(self.dns)
        self.auth = check("Proxy requires authentication", False)
        self.user = QLineEdit()
        self.password = QLineEdit(echoMode=QLineEdit.Password)
        form.addRow(self.auth)
        form.addRow("Username", self.user)
        form.addRow("Password", self.password)
        form.addRow(QLabel("Credentials stay in Windows Credential Manager for this user. "
                           "Re-enter them after moving the app to another computer.", wordWrap=True))
        diagnostics, tests = section("Connection test")
        layout.addWidget(diagnostics)
        self.test = button("Test connection", self.start)
        tests.addRow(self.test, QLabel("Tests the values above without saving or requesting a video.", wordWrap=True))
        self.result = QLabel(wordWrap=True, textFormat=Qt.PlainText)
        self.result.setTextInteractionFlags(Qt.TextSelectableByMouse)
        tests.addRow(self.result)
        for field in (self.enabled, self.dns, self.auth):
            field.toggled.connect(self.changed)
        for field in (self.user, self.password):
            field.textChanged.connect(self.changed)
        self.timeout.valueChanged.connect(self.changed)
        self.host.textChanged.connect(self.endpoint_changed)
        self.port.valueChanged.connect(self.endpoint_changed)
        self.protocol.currentTextChanged.connect(self.endpoint_changed)

    def endpoint_changed(self):
        # Never reuse a stored password after switching to another server.
        self.password.clear()
        self.changed()

    def load(self, route):
        self.enabled.setChecked(route.enabled)
        self.protocol.setCurrentText(route.protocol)
        self.host.setText(route.host)
        self.port.setValue(route.port)
        self.timeout.setValue(route.timeout)
        self.dns.setChecked(route.remote_dns)
        self.auth.setChecked(route.auth)
        self.user.setText(route.username)
        self.password.setText(route.password)
        self.changed()
        if route.auth and not route.password:
            self.result.setText("Saved credentials unavailable. Enter them again before using this proxy.")

    def value(self):
        return network.Route(self.enabled.isChecked(), self.protocol.currentText(), self.host.text().strip(),
                             self.port.value(), self.dns.isChecked(), self.timeout.value(), self.auth.isChecked(),
                             self.user.text() if self.auth.isChecked() else "",
                             self.password.text() if self.auth.isChecked() else "")

    def changed(self):
        enabled = self.enabled.isChecked()
        for field in (self.protocol, self.host, self.port, self.timeout, self.auth):
            field.setEnabled(enabled)
        self.dns.setEnabled(enabled and self.protocol.currentText() == "SOCKS5")
        self.dns.setVisible(self.protocol.currentText() == "SOCKS5")
        for field in (self.user, self.password):
            field.setEnabled(enabled and self.auth.isChecked())
        self.result.clear()
        self.edited()

    def start(self):
        self.snapshot = self.value()
        if self.snapshot.enabled:
            try:
                self.snapshot.validate()
            except ValueError as exc:
                self.result.setText(str(exc))
                return
        self.test.setEnabled(False)
        self.result.setText("Testing connection…")
        self.task = self.pool.submit(youtube_tools.network_check, self.snapshot)
        self.timer.start(120)

    def poll(self):
        if not self.task.done():
            return
        self.timer.stop()
        self.test.setEnabled(True)
        if self.snapshot == self.value():
            self.result.setText("Connection test failed." if self.task.exception() else self.task.result())
        self.task = self.snapshot = None
