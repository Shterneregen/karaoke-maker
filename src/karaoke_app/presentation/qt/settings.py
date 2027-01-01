"""Tabbed preferences and maintenance tools for both installation modes."""
from copy import deepcopy
import platform

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QScrollArea, QTabWidget, QVBoxLayout, QWidget,
)

from karaoke_app.application.services import SettingsInput, SettingsService
from karaoke_app.application.services.diagnostics import Check, DiagnosticOptions, Diagnostics
from karaoke_app.core import config
from karaoke_app.infrastructure import build_info, desktop, network, portable_models
from .network import NetworkPanel
from .components import ComponentManager, ModelManager
from .diagnostic_table import DiagnosticTable
from .forms import style_tabs, FileField, button, check, combo, open_local, row, section
from .storage import CachePanel
from .youtube import YouTubePanel


REPOSITORY = "https://github.com/Shterneregen/karaoke-maker"
TABS = ("General", "Processing", "Network", "Components", "Models", "Storage", "Advanced", "About")


class SettingsPage(QWidget):
    def __init__(self, cfg, saved, pool, storage_busy=lambda: False):
        super().__init__()
        self.setObjectName("workflow")
        self.cfg, self.saved, self.pool, self.storage_busy = cfg, saved, pool, storage_busy
        self.mode = "Thin Portable" if config.PORTABLE else "Full installation"
        self.version = build_info.semver()
        self.diagnostic_job = self.checked = None
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll_diagnostics)
        self.prefs = desktop.preferences()
        self.syncing = True
        outer = QVBoxLayout(self)
        header = QHBoxLayout()
        header.addWidget(QLabel("Settings", objectName="title"))
        header.addStretch()
        self.identity = QLabel(f"KaraokeMaker v{self.version}    |    {self.mode}", objectName="detail")
        header.addWidget(self.identity)
        outer.addLayout(header)
        self.tabs = QTabWidget()
        style_tabs(self.tabs)
        outer.addWidget(self.tabs, 1)
        self.pages = {}
        for title in TABS:
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            body = QWidget()
            layout = QVBoxLayout(body)
            layout.setSpacing(12)
            layout.setAlignment(Qt.AlignTop)
            if title in ("General", "Network", "Advanced", "About"):
                body.setMaximumWidth(850)
            scroll.setWidget(body)
            self.tabs.addTab(scroll, title)
            self.pages[title] = layout
        self.make_forms()
        self.network = NetworkPanel(pool, self.edited)
        self.pages["Network"].addWidget(self.network)
        self.make_components()
        self.make_storage()
        self.make_about()
        self.status = QLabel(wordWrap=True)
        self.status.setTextFormat(Qt.PlainText)
        footer = QHBoxLayout()
        self.reset = button("Reset to defaults", self.defaults)
        self.discard = button("Discard", self.restore)
        self.apply = button("Save changes", self.save, True)
        footer.addWidget(self.reset)
        footer.addWidget(self.status, 1)
        footer.addWidget(self.discard)
        footer.addWidget(self.apply)
        outer.addLayout(footer)
        self.invalidate()
        self.restore()
        self.tabs.currentChanged.connect(self.tab_changed)
        last = self.prefs.get("settings_tab")
        self.tabs.setCurrentIndex(TABS.index(last) if last in TABS else 0)
        self.tab_changed()

    def make_forms(self):
        general = self.pages["General"]
        projects, form = section("Projects")
        self.output = FileField("Output folder", directory=True)
        form.addRow("Output folder", self.output)
        self.destination = combo(["Editor", "Player", "Stay on New Project"])
        form.addRow("After generation", self.destination)
        general.addWidget(projects)
        interface, form = section("Interface and startup")
        self.collapsed = check("Start with a collapsed sidebar")
        self.details = check("Show processing details on New Project")
        self.startup = combo(["Projects", "New Project", "Settings"])
        form.addRow("Start page", self.startup)
        form.addRow(self.collapsed)
        form.addRow(self.details)
        general.addWidget(interface)

        audio, form = section("Audio processing")
        catalog = portable_models.catalog()
        self.language = combo(["auto", "en", "ru", "de", "es", "fr", "it"], editable=True)
        self.whisper = combo([m.name for m in catalog if m.family == "Whisper"], editable=True)
        self.demucs = combo([m.name for m in catalog if m.family == "Demucs"], editable=True)
        self.device = combo(["auto", "cpu", "cuda"], editable=True)
        self.compute = combo(["float16", "float32", "int8", "int8_float16"], editable=True)
        self.alignment = combo(["Automatic", "Forced Alignment", "Whisper"])
        self.processing = (self.language, self.whisper, self.demucs, self.device, self.compute, self.alignment)
        for label, field in zip(("Language", "Whisper model", "Demucs model", "Device", "Compute type",
                                 "Lyrics alignment"), self.processing):
            form.addRow(label, field)
            field.currentTextChanged.connect(self.invalidate_checks)
        environment, info = section("Processing environment")
        self.environment = QLabel(wordWrap=True)
        self.environment.setTextFormat(Qt.PlainText)
        info.addRow(self.environment)
        info.addRow(button("Check components", lambda: self.go("Components")))
        info.addRow(button("Manage models", lambda: self.go("Models")))
        info.addRow(QLabel("Select a model or type its name. Custom models require online or shared storage.",
                           objectName="detail", wordWrap=True))
        audio.setMaximumWidth(660)
        environment.setMaximumWidth(570)
        self.pages["Processing"].addLayout(row(audio, environment))

        llm, fields = section("Optional LLM cleanup")
        self.enabled = check("Clean up transcribed text when lyrics are missing")
        self.url, self.key, self.model = QLineEdit(), QLineEdit(), QLineEdit()
        self.key.setEchoMode(QLineEdit.Password)
        fields.addRow(self.enabled)
        for label, widget in (("Base URL", self.url), ("API key", self.key), ("Model", self.model)):
            fields.addRow(label, widget)
            self.enabled.toggled.connect(widget.setEnabled)
        self.pages["Advanced"].addWidget(llm)
        logs, form = section("Diagnostics")
        self.log_checks = check("Save diagnostic results to the local log")
        form.addRow(self.log_checks)
        form.addRow(QLabel("Open logs from Components. Logs exclude API keys and song text.", wordWrap=True))
        self.pages["Advanced"].addWidget(logs)
        for box in (*self.processing, self.destination, self.startup):
            box.currentTextChanged.connect(self.edited)
        for field in (self.output.edit, self.url, self.key, self.model):
            field.textChanged.connect(self.edited)
        for toggle in (self.collapsed, self.details, self.enabled, self.log_checks):
            toggle.toggled.connect(self.edited)

    def make_components(self):
        page = self.pages["Components"]
        self.youtube = YouTubePanel(self)
        page.addWidget(self.youtube)
        self.run_checks = button("Run diagnostics", self.start_diagnostics, True)
        self.summary = QLabel("Check the current processing settings without downloading models.", wordWrap=True)
        self.summary.setTextFormat(Qt.PlainText)
        page.addLayout(row(self.run_checks, self.summary))
        self.results = DiagnosticTable()
        self.results.setMinimumHeight(340)
        self.results.hide()
        page.addWidget(self.results)
        self.components = ComponentManager(self, self.allowed)
        if config.PORTABLE:
            self.components.changed.connect(self.invalidate)
            page.addWidget(self.components)
        else:
            page.addWidget(QLabel("Use the installation scripts to update the processing runtimes.",
                                  objectName="detail"))
        page.addLayout(row(button("Manage models", lambda: self.go("Models")), button("Open logs", self.show_logs)))

    def make_storage(self):
        self.catalog = ModelManager(self, self.allowed)
        self.cached = CachePanel(self, self.pool, models=True, allowed=self.allowed)
        self.media = CachePanel(self, self.pool, models=False, allowed=self.allowed)
        self.catalog.changed.connect(self.invalidate)
        self.catalog.selected.connect(self.select_model)
        self.cached.updated.connect(self.storage_changed)
        self.media.updated.connect(self.storage_changed)
        self.model_view = combo(["Model catalog", "Cached files and location"])
        self.model_view.currentIndexChanged.connect(self.show_models)
        page = self.pages["Models"]
        page.addWidget(self.model_view)
        page.addWidget(self.catalog)
        page.addWidget(self.cached)
        self.cached.hide()
        page = self.pages["Storage"]
        page.addWidget(QLabel("Disk usage and Media Library", objectName="active"))
        page.addWidget(self.media)
        self.open_library = QPushButton("Open Media Library")
        page.addLayout(row(self.open_library, button("Manage models", lambda: self.go("Models")),
                           button("Manage components", lambda: self.go("Components"))))

    def make_about(self):
        page = self.pages["About"]
        page.addWidget(QLabel("KaraokeMaker", objectName="title"))
        channel = self.version.split("+")[0].partition("-")[2].split(".")[0].title() or "Stable"
        group, form = section("Application")
        form.addRow("Version", QLabel(self.version))
        form.addRow("Channel", QLabel(channel))
        form.addRow("Installation", QLabel(self.mode))
        form.addRow("System", QLabel(f"{platform.system()} {platform.release()} / {platform.machine()}"))
        page.addWidget(group)
        page.addLayout(row(button("Release notes", lambda: self.open_url("/releases")),
                           button("Check for updates", lambda: self.open_url("/releases/latest")),
                           button("Open GitHub", lambda: self.open_url(""))))
        page.addWidget(QLabel("Updates open in your browser. Compare the latest release with your version.",
                              objectName="detail", wordWrap=True))
        technical = button("Technical information", lambda: self.build.setVisible(technical.isChecked()))
        technical.setCheckable(True)
        page.addWidget(technical)
        self.build = QLabel(wordWrap=True)
        self.build.setTextFormat(Qt.PlainText)
        self.build.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.build.hide()
        page.addWidget(self.build)
        self.build_task = self.pool.submit(build_info.version)
        self.build_timer = QTimer(self)
        self.build_timer.timeout.connect(self.show_build)
        self.build_timer.start(100)
        self.show_build()

    def open_url(self, suffix):
        if not QDesktopServices.openUrl(QUrl(REPOSITORY + suffix)):
            self.status.setText("Could not open the browser.")

    def show_build(self):
        if self.build_task.done():
            self.build_timer.stop()
            self.build.setText("Unknown build" if self.build_task.exception() else self.build_task.result())

    def show_logs(self):
        try:
            desktop.log_folder().mkdir(exist_ok=True)
            open_local(self, desktop.log_folder())
        except OSError as exc:
            self.status.setText(str(exc))

    def go(self, title):
        self.tabs.setCurrentIndex(TABS.index(title))

    def tab_changed(self):
        title = TABS[self.tabs.currentIndex()]
        self.reset.setVisible(title in ("General", "Processing", "Network", "Advanced"))
        if not self.isVisible():
            return
        if title == "Components":
            self.youtube.refresh()
            if config.PORTABLE:
                self.components.refresh()
            if self.checked is None and not self.diagnostic_job:
                self.start_diagnostics()
        elif title == "Storage":
            self.media.scan()
        elif title == "Models":
            self.show_models()

    def showEvent(self, event):
        super().showEvent(event)
        self.tab_changed()

    def show_models(self):
        cached = bool(self.model_view.currentIndex())
        self.cached.setVisible(cached)
        self.catalog.setVisible(not cached)
        if cached:
            self.cached.scan()
        else:
            self.catalog.refresh()

    def storage_changed(self):
        self.invalidate()
        if self.catalog.isVisible():
            self.catalog.refresh()
        if self.components.isVisible() and config.PORTABLE:
            self.components.refresh()

    def select_model(self, family, name):
        if family == "Alignment":
            self.language.setCurrentText(name)
            self.alignment.setCurrentText("Forced Alignment")
        else:
            (self.whisper if family == "Whisper" else self.demucs).setCurrentText(name)
        self.go("Processing")

    def maintaining(self):
        return self.youtube.updating or any(panel.job and panel.mutating for panel in (self.cached, self.media))

    def allowed(self):
        if self.diagnostic_job or self.storage_busy() or self.maintaining():
            self.status.setText("Wait for active jobs to finish before changing components or storage.")
            return False
        return True

    def options(self):
        return DiagnosticOptions(self.whisper.currentText().strip() or "small",
                                 self.demucs.currentText().strip() or "htdemucs",
                                 self.language.currentText().strip() or "en", self.alignment.currentText(),
                                 self.device.currentText().strip() or "auto",
                                 self.compute.currentText().strip() or "float16")

    def invalidate(self):
        self.results.hide()
        self.summary.setText("Run diagnostics to check the current settings.")
        self.environment.setText("Run diagnostics in Components to see the selected runtime and device.")
        self.checked = None

    def invalidate_checks(self):
        if self.checked and self.checked != self.options():
            self.invalidate()

    def start_diagnostics(self):
        if self.diagnostic_job or self.maintaining():
            return
        self.run_checks.setEnabled(False)
        self.invalidate()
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
        if job.options != self.options():
            self.invalidate()
            self.summary.setText("Settings changed. Run diagnostics again.")
            return
        try:
            rows = job.results()
        except Exception as exc:
            self.summary.setText(f"Could not read diagnostics. {exc}")
            return
        self.checked = job.options
        if job.options.language == "auto":
            rows = [Check(r.name, "Optional", r.detail) if r.name == "Alignment" and r.status == "Not cached"
                    else r for r in rows]
        issues = sum(r.status in ("Missing", "Error", "Unavailable") for r in rows)
        downloads = sum(r.status == "Not cached" for r in rows)
        self.summary.setText(f"{len(rows)} checks finished. Issues: {issues}. Models not cached: {downloads}.")
        generation = next((r for r in rows if r.name == "Generation"), None)
        if generation and generation.status == "OK" and not issues and not downloads:
            self.summary.setText("Ready to generate  |  " + generation.detail)
        if self.prefs.get("log_checks", True) and not desktop.record_event(
                "diagnostics", "issues" if issues else "completed", rows):
            self.summary.setText(self.summary.text() + " Could not save the log.")
        self.environment.setText("\n\n".join(f"{r.name}  |  {r.detail}" for r in rows
                                             if r.name in ("GPU", "Generation", "Whisper", "Demucs")))
        self.results.populate(rows)
        self.results.show()
        self.results.scrollToTop()

    def close_diagnostics(self):
        self.timer.stop()
        if self.diagnostic_job:
            self.diagnostic_job.close()

    def inputs(self):
        return SettingsInput(language=self.language.currentText(), whisper_model=self.whisper.currentText(),
                             demucs_model=self.demucs.currentText(), device=self.device.currentText(),
                             compute_type=self.compute.currentText(), output_dir=self.output.value(),
                             alignment=self.alignment.currentText(), llm_enabled=self.enabled.isChecked(),
                             llm_base_url=self.url.text(), llm_api_key=self.key.text(), llm_model=self.model.text())

    def interface(self):
        destination = self.destination.currentText()
        return dict(auto_open=self.destination.currentIndex() != 2,
                    destination=destination if self.destination.currentIndex() != 2 else "Editor",
                    collapsed=self.collapsed.isChecked(), details=self.details.isChecked(),
                    startup=self.startup.currentText(), log_checks=self.log_checks.isChecked())

    def load_form(self, cfg, prefs, *, reset_network=True):
        self.syncing = True
        self.output.edit.setText(cfg.output_dir)
        for field, value in zip(self.processing, (cfg.language, cfg.whisper_model, cfg.demucs_model,
                                                  cfg.device, cfg.compute_type, cfg.alignment)):
            field.setCurrentText(value)
        self.enabled.setChecked(cfg.llm.enabled)
        for field, value in ((self.url, cfg.llm.base_url), (self.key, cfg.llm.api_key), (self.model, cfg.llm.model)):
            field.setText(value)
            field.setEnabled(cfg.llm.enabled)
        self.destination.setCurrentText(prefs.get("destination", "Editor") if prefs.get("auto_open", True)
                                        else "Stay on New Project")
        self.startup.setCurrentText(prefs.get("startup", "Projects"))
        self.collapsed.setChecked(prefs.get("collapsed") is True)
        self.details.setChecked(prefs.get("details") is True)
        self.log_checks.setChecked(prefs.get("log_checks") is not False)
        if reset_network:
            self.network.load_routes(prefs)
        self.syncing = False

    def restore(self):
        self.load_form(self.cfg, self.prefs)
        self.baseline = self.inputs(), self.interface(), self.network.values()
        self.edited()

    def defaults(self):
        if TABS[self.tabs.currentIndex()] == "Network":
            self.network.load(network.Route())
            return
        self.load_form(config.AppConfig(), {}, reset_network=False)
        self.edited()

    def edited(self):
        if self.syncing:
            return
        self.dirty = self.baseline != (self.inputs(), self.interface(), self.network.values())
        self.status.setText("Unsaved changes" if self.dirty else "")
        self.apply.setVisible(self.dirty)
        self.discard.setVisible(self.dirty)

    def can_leave(self):
        if self.maintaining():
            self.status.setText("Wait for component or storage changes to finish.")
            return False
        if not self.dirty:
            return True
        choice = QMessageBox.question(self, "Unsaved settings", "Save changes before leaving Settings?",
                                      QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel, QMessageBox.Cancel)
        if choice == QMessageBox.Discard:
            self.restore()
            return True
        return choice == QMessageBox.Save and self.save()

    def save(self):
        changes = self.interface()
        try:
            routes = {key: route for key, route in self.network.values().items()
                      if route != self.baseline[2][key]}
            for key, route in routes.items():
                try:
                    route.validate()
                except ValueError as exc:
                    self.go("Network")
                    self.network.service.setCurrentIndex(list(network.SERVICES).index(key))
                    raise ValueError(f"{network.SERVICES[key]}: {exc}") from None
            cfg = self.cfg
            if self.inputs() != self.baseline[0]:
                cfg = SettingsService(deepcopy(self.cfg)).apply(self.inputs())
            if routes:
                changes.update(network.save_routes(routes, **changes))
            else:
                desktop.update_preferences(**changes)
        except (OSError, ValueError) as exc:
            self.status.setText(str(exc))
            return False
        self.cfg = cfg
        self.prefs.update(changes)
        self.restore()
        self.saved(self.cfg)
        self.status.setText("Settings saved. Running jobs keep their original settings.")
        return True
