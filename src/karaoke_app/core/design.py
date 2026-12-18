"""Named, portable video styles. Project media and encoding stay out of templates."""
from dataclasses import asdict, dataclass
import json
from pathlib import Path
from tempfile import NamedTemporaryFile

from . import config
from .subtitles import Appearance, color


@dataclass(frozen=True)
class VideoStyle:
    appearance: Appearance
    background: str
    darken: int
    source: str = ""

    @classmethod
    def from_options(cls, options):
        source = options.source if options.source in ("Gradient", "Solid color", "Visualizer") else ""
        return cls(options.appearance, options.background, options.darken, source)

    def validate(self):
        a = self.appearance
        for value in (a.text, a.highlight, a.outline, self.background):
            color(value)
        if (self.source not in ("", "Gradient", "Solid color", "Visualizer")
                or a.mode not in ("Progressive", "Classic", "Line", "Word")
                or a.layout not in ("Alternating", "Current + Next")
                or a.position not in ("Top", "Center", "Bottom", "Custom")
                or not isinstance(a.font, str) or not a.font.strip() or any(c in a.font for c in ",{}\r\n")
                or not all(type(v) is bool for v in (a.progress, a.next_line, a.countdown))):
            raise ValueError("Invalid template settings.")
        for value, low, high in ((a.size, 24, 120), (a.horizontal, 240, 1680),
                                 (a.vertical, 80, 855), (a.stroke, 0, 12),
                                 (a.shadow, 0, 16), (self.darken, 0, 100)):
            if type(value) is not int or not low <= value <= high:
                raise ValueError("Template value is out of range.")


class TemplateStore:
    def __init__(self):
        self.path = config.CONFIG_PATH.with_name("video_templates.json")

    def read(self):
        if not self.path.exists():
            return {}
        data = json.loads(self.path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("Invalid template library.")
        return data

    def load(self, name):
        try:
            values = self.read()[name]
            fields = values.pop("appearance")
            if fields.get("mode") == "Classic":
                fields.update(layout="Alternating", mode="Progressive")
            else:
                # Templates saved before layouts were independent kept the active line on top.
                fields.setdefault("layout", "Current + Next")
            appearance = Appearance(**fields)
            style = VideoStyle(appearance, **values)
            style.validate()
            return style
        except (TypeError, AttributeError, KeyError) as exc:
            raise ValueError("Cannot load this template.") from exc

    def save(self, name, style, overwrite=False):
        name = name.strip()
        if not name or len(name) > 80:
            raise ValueError("Enter a template name of 1 to 80 characters.")
        data = self.read()
        if name in data and not overwrite:
            raise FileExistsError("Template already exists.")
        style.validate()
        data[name] = asdict(style)
        self._write(data)

    def delete(self, name):
        data = self.read()
        data.pop(name, None)
        self._write(data)

    def _write(self, data):
        with NamedTemporaryFile(dir=self.path.parent, delete=False) as file:
            temp = Path(file.name)
        try:
            temp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            temp.replace(self.path)
        finally:
            temp.unlink(missing_ok=True)
