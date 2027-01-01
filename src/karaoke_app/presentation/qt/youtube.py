"""On-demand YouTube checks and updates for both installation modes."""
from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import QGroupBox, QLabel, QMessageBox, QPlainTextEdit, QVBoxLayout

from karaoke_app.infrastructure import youtube_tools as tools
from karaoke_app.infrastructure import components, network
from .components import ensure_tools
from .forms import button, row


class YouTubePanel(QGroupBox):
    def __init__(self, settings):
        super().__init__("YouTube")
        self.settings = settings
        self.task = self.release = self.log_task = None
        self.deno = None
        self.updating = False
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)
        layout = QVBoxLayout(self)
        self.report = QLabel("Check yt-dlp, JavaScript, media tools and connectivity to YouTube and GitHub.",
                             wordWrap=True, textFormat=Qt.PlainText)
        layout.addWidget(self.report)
        self.check_button = button("Check YouTube", self.check)
        self.update_button = button("Update yt-dlp", self.update_tool)
        self.update_button.setEnabled(False)
        self.deno_button = button("Install Deno", self.install_deno)
        self.deno_button.setEnabled(False)
        layout.addLayout(row(self.check_button, self.update_button, self.deno_button))
        self.last = QLabel(wordWrap=True, textFormat=Qt.PlainText)
        self.log = QPlainTextEdit(readOnly=True)
        self.log.setFixedHeight(125)
        self.log.hide()
        self.toggle = button("Request and error log", self.toggle_log)
        layout.addLayout(row(self.last, self.toggle))
        layout.addWidget(self.log)

    def toggle_log(self):
        self.log.setVisible(self.log.isHidden())
        if not self.log.isHidden():
            self.refresh()

    def refresh(self):
        self.log_task = self.settings.pool.submit(tools.history)
        self.timer.start(120)

    def check(self):
        self.report.setText("Checking local tools, YouTube and GitHub…")
        self.start(tools.check)

    def install_deno(self):
        if not self.deno or not self.settings.allowed():
            return
        self.updating = True
        try:
            installed = ensure_tools(self, (self.deno,), manual=True)
        finally:
            self.updating = False
        if installed:
            self.settings.invalidate()
            if components.config.PORTABLE:
                self.settings.components.refresh()
            self.check()

    def update_tool(self):
        if not self.release or not self.settings.allowed():
            return
        release = self.release
        message = (f"Download yt-dlp {release.tag} ({release.size / 1024**2:.1f} MiB) from GitHub? "
                   "This app-local copy takes priority over the original installation.")
        if QMessageBox.question(self, "Update yt-dlp", message) != QMessageBox.Yes:
            return
        self.updating = True
        self.report.setText(f"Downloading and verifying yt-dlp {release.tag}…")
        self.start(tools.install, release)

    def start(self, action, *args):
        self.update_button.setEnabled(False)
        self.check_button.setEnabled(False)
        self.deno_button.setEnabled(False)
        self.task = self.settings.pool.submit(network.run_with_routes, network.snapshot(), action, *args)
        self.timer.start(120)

    def poll(self):
        if self.log_task and self.log_task.done():
            last, history = self.log_task.result() if not self.log_task.exception() else ("", "")
            self.log_task = None
            self.last.setText("Last yt-dlp request  " + last if last else
                              "No yt-dlp requests recorded.")
            self.log.setPlainText(history or "No requests recorded.")
        if self.task and self.task.done():
            task, self.task = self.task, None
            if self.updating:
                if task.exception():
                    self.report.setText("Update failed. Check connectivity, file permissions and verification "
                                        "in the error log. The previous installation is unchanged.")
                else:
                    self.report.setText(f"Using yt-dlp {self.release.tag}. Retry analysis in Download Center.")
                    self.release = None
                    self.settings.invalidate()
                self.updating = False
                self.refresh()
            elif task.exception():
                self.report.setText("Could not check the environment. Check local tool permissions.")
                self.release = None
            else:
                report, self.release, self.deno = task.result()
                self.report.setText(report)
                self.refresh()
            self.check_button.setEnabled(True)
            self.update_button.setEnabled(bool(self.release))
            self.deno_button.setText("Update Deno" if components.DENO.ready() else "Install Deno")
            self.deno_button.setEnabled(bool(self.deno))
        if not self.task and not self.log_task:
            self.timer.stop()
