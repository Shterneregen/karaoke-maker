from copy import deepcopy

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QLabel, QLineEdit

from karaoke_app.core import config
from karaoke_app.application.services.diagnostics import DiagnosticOptions, Diagnostics

from karaoke_app.application.services import SettingsInput, SettingsService
from karaoke_app.infrastructure.desktop import log_folder, record_event
from karaoke_app.infrastructure import build_info
from .components import ComponentManager
from .diagnostic_table import DiagnosticTable
from .storage import StorageDialog
from .forms import FileField, Page, button, check, combo, open_local, row, section


class SettingsPage(Page):
    def __init__(self, cfg, saved, pool, storage_busy=lambda: False):
        super().__init__("Settings", "Changes apply to new jobs. Running jobs keep their original settings.")
        self.mode = "Thin Portable" if config.PORTABLE else "Full installation"
        self.build = QLabel(wordWrap=True)
        self.build.setTextFormat(Qt.PlainText)
        self.build.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.content.addWidget(self.build)
        self.build_task = pool.submit(build_info.version)
        self.build_timer = QTimer(self)
        self.build_timer.timeout.connect(self.show_build)
        self.build_timer.start(100)
        self.show_build()
        self.cfg = cfg
        self.saved = saved
        general, form = section("Audio processing")
        self.language = QLineEdit(cfg.language)
        self.whisper = QLineEdit(cfg.whisper_model)
        self.demucs = combo(["htdemucs", "mdx_extra"], cfg.demucs_model, True)
        self.device = combo(["auto", "cpu", "cuda"], cfg.device, True)
        self.compute = combo(["float16", "float32", "int8", "int8_float16"], cfg.compute_type, True)
        self.alignment = combo(["Automatic", "Forced Alignment", "Whisper"], cfg.alignment)
        self.output = FileField("Output folder", directory=True)
        self.output.edit.setText(cfg.output_dir)
        form.addRow("Language", self.language)
        form.addRow("Whisper model", self.whisper)
        form.addRow("Demucs model", self.demucs)
        form.addRow("Device", self.device)
        form.addRow("Compute type", self.compute)
        form.addRow("Lyrics alignment", self.alignment)
        llm, fields = section("Optional LLM cleanup")
        self.enabled = check("Clean up text when lyrics are missing", cfg.llm.enabled)
        self.url = QLineEdit(cfg.llm.base_url)
        self.key = QLineEdit(cfg.llm.api_key)
        self.key.setEchoMode(QLineEdit.Password)
        self.model = QLineEdit(cfg.llm.model)
        fields.addRow(self.enabled)
        fields.addRow("Base URL", self.url)
        fields.addRow("API key", self.key)
        fields.addRow("Model", self.model)
        self.content.addLayout(row(general, llm))
        storage, folder = section("Projects")
        folder.addRow("Output folder", self.output)
        self.content.addWidget(storage)
        self.content.addLayout(row(button("Save settings", self.save, True), self.status))

        self.storage_busy = storage_busy
        self.pool = pool
        local, controls = section("Local storage")
        self.manage = button("Manage cache and models", self.manage_storage)
        controls.addRow(self.manage, button("Open diagnostic logs", self.show_logs))
        self.content.addWidget(local)
        self.components = button("Component Manager", self.manage_components)
        controls.addRow(self.components)
        self.diagnostic_job = None
        self.checked = None
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll_diagnostics)
        self.reveal = QTimer(self)
        self.reveal.setSingleShot(True)
        self.reveal.timeout.connect(self.reveal_results)
        diagnostics, checks = section("System diagnostics")
        self.run_checks = button("Run diagnostics", self.start_diagnostics)
        self.summary = QLabel("Check these settings without saving or downloading models.", wordWrap=True)
        self.summary.setTextFormat(Qt.PlainText)
        checks.addRow(self.run_checks, self.summary)
        self.results = DiagnosticTable()
        self.results.hide()
        checks.addRow(self.results)
        self.content.addWidget(diagnostics)
        for field in (self.whisper, self.language):
            field.textChanged.connect(self.invalidate_checks)
        for field in (self.demucs, self.device, self.compute, self.alignment):
            field.currentTextChanged.connect(self.invalidate_checks)

    def show_build(self):
        version = "Checking..."
        if self.build_task.done():
            self.build_timer.stop()
            version = "Unknown" if self.build_task.exception() else self.build_task.result()
        self.build.setText(f"Mode: {self.mode}     |     Build version: {version}")

    def show_logs(self):
        try:
            log_folder().mkdir(exist_ok=True)
            open_local(self, log_folder())
        except OSError as exc:
            self.status.setText(str(exc))

    def manage_components(self):
        if self.diagnostic_job or self.storage_busy():
            self.status.setText("Wait for active jobs to finish before managing components.")
            return
        dialog = ComponentManager(self, self.options())
        dialog.exec()
        dialog.deleteLater()
        self.checked = None
        self.results.hide()
        self.summary.setText("Run diagnostics to check installed components.")

    def manage_storage(self):
        if self.diagnostic_job or self.storage_busy():
            self.status.setText("Wait for active jobs to finish before managing storage.")
            return
        dialog = StorageDialog(self, self.pool)
        dialog.exec()
        if dialog.changed:
            self.checked = None
            self.results.hide()
            self.summary.setText("Storage changed. Run diagnostics again.")
        dialog.deleteLater()

    def options(self):
        return DiagnosticOptions(self.whisper.text().strip() or "small",
                                 self.demucs.currentText().strip() or "htdemucs",
                                 self.language.text().strip() or "en", self.alignment.currentText(),
                                 self.device.currentText().strip() or "auto",
                                 self.compute.currentText().strip() or "float16")

    def invalidate_checks(self):
        if self.checked and self.checked != self.options():
            self.results.hide()
            self.summary.setText("Settings changed. Run diagnostics again.")
            self.checked = None

    def start_diagnostics(self):
        if self.diagnostic_job:
            return
        self.run_checks.setEnabled(False)
        self.results.hide()
        self.checked = None
        self.diagnostic_job = Diagnostics(self.pool, self.options())
        self.timer.start(150)
        self.poll_diagnostics()

    def poll_diagnostics(self):
        job = self.diagnostic_job
        pending = job.pending()
        if pending:
            self.summary.setText("Checking " + ", ".join(pending) + "...")
            return
        self.timer.stop()
        self.diagnostic_job = None
        self.run_checks.setEnabled(True)
        self.checked = job.options
        if self.checked != self.options():
            self.invalidate_checks()
            return
        try:
            rows = job.results()
        except Exception as exc:
            self.summary.setText(f"Could not read diagnostics. {exc}")
            return
        issues = sum(item.status in ("Missing", "Error", "Unavailable") for item in rows)
        downloads = sum(item.status == "Not cached" for item in rows)
        self.summary.setText(f"{len(rows)} checks finished. Issues: {issues}. Models not cached: {downloads}.")
        if not record_event("diagnostics", "issues" if issues else "completed", rows):
            self.summary.setText(self.summary.text() + " Could not save the log.")
        self.results.populate(rows)
        self.results.show()
        # Wait for the scroll area's layout pass before revealing the new rows.
        self.reveal.start(0)

    def reveal_results(self):
        self.results.resizeRowsToContents()
        self.results.scrollToTop()
        if self.results.isVisible():
            self.ensureWidgetVisible(self.results)

    def close_diagnostics(self):
        self.timer.stop()
        if self.diagnostic_job:
            self.diagnostic_job.close()

    def save(self):
        data = SettingsInput(
            language=self.language.text(), whisper_model=self.whisper.text(),
            demucs_model=self.demucs.currentText(), device=self.device.currentText(),
            compute_type=self.compute.currentText(), output_dir=self.output.value(),
            alignment=self.alignment.currentText(), llm_enabled=self.enabled.isChecked(),
            llm_base_url=self.url.text(), llm_api_key=self.key.text(), llm_model=self.model.text(),
        )
        try:
            self.cfg = SettingsService(deepcopy(self.cfg)).apply(data)
        except (OSError, ValueError) as exc:
            self.status.setText(str(exc))
            return
        self.output.edit.setText(self.cfg.output_dir)
        self.saved(self.cfg)
        self.status.setText("Settings saved.")
