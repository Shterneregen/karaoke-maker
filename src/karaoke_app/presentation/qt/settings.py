from copy import deepcopy

from PySide6.QtWidgets import QLineEdit

from karaoke_app.application.services import SettingsInput, SettingsService
from .forms import FileField, Page, button, check, combo, row, section


class SettingsPage(Page):
    def __init__(self, cfg, saved):
        super().__init__("Settings", "Changes apply to new jobs. Running jobs keep their original settings.")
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
