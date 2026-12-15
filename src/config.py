"""Persistent application preferences and operation-scoped library paths."""
from apium_lib.localization import LANGUAGES, tr
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import asdict, dataclass, field
import json
import os
from pathlib import Path
import re
import tempfile
import sys

REPO_ROOT = Path(__file__).resolve().parents[1]
RESOURCE_DIR = (Path(sys._MEIPASS) / "resource") if getattr(sys, "frozen", False) else REPO_ROOT / "resource"
if not RESOURCE_DIR.is_dir(): RESOURCE_DIR = Path(sys.prefix) / "share" / "apium_library_manager"
TEMP_DIR = Path(tempfile.gettempdir()) / "apium_library_manager"


@dataclass(frozen=True)
class GitSettings:
    enabled: bool = False
    remote: str = "origin"
    branch: str = ""
    author_name: str = ""
    author_email: str = ""
    sync_mode: str = "automatic"
    paused: bool = False
    executable: str = "git"
    check_interval_minutes: int = 5

    def validate(self):
        if type(self.check_interval_minutes) is not int or not 1 <= self.check_interval_minutes <= 1440:
            raise ValueError("Remote check interval must be between 1 and 1440 minutes")
        if self.sync_mode not in ("automatic", "manual"):
            raise ValueError("Invalid synchronization mode")
        if self.enabled and (not self.author_name.strip() or not self.author_email.strip()):
            raise ValueError("Git author name and email are required")
        if any("\n" in value or "\r" in value for value in (self.author_name, self.author_email)):
            raise ValueError("Invalid Git identity")


@dataclass(frozen=True)
class LibraryPaths:
    name: str
    root: Path
    symbols: Path
    footprints: Path
    models: Path
    model_variable: str
    git: GitSettings = field(default_factory=GitSettings)

    @classmethod
    def discover(cls, folder, name=None):
        root = Path(folder).expanduser().resolve()
        symbols = sorted(root.glob("symbols/*.kicad_sym")) + sorted(root.glob("*.kicad_sym"))
        footprints = sorted(root.glob("footprints/*.pretty")) + sorted(root.glob("*.pretty"))
        if len(symbols) != 1 or len(footprints) != 1:
            raise ValueError(tr('Choose a library folder containing exactly one .kicad_sym file and one .pretty folder (directly or in symbols/ and footprints/).'))
        alias = symbols[0].stem
        variable = re.sub(r"[^A-Z0-9_]", "_", alias.upper()) + "_LIB"
        return cls(name or alias, root, symbols[0], footprints[0], root / "3dmodels", variable)

    def validate(self):
        self.git.validate()
        if not self.name.strip():
            raise ValueError(tr('Each library needs a name.'))
        if not self.root.is_dir() or not self.symbols.is_file() or not self.footprints.is_dir():
            raise ValueError(tr("Library '{p0}' has missing paths.", p0=self.name))
        if self.symbols.suffix != ".kicad_sym" or self.footprints.suffix != ".pretty":
            raise ValueError(tr('Select a .kicad_sym file and a .pretty folder.'))
        for path in (self.symbols, self.footprints, self.models):
            if not path.resolve().is_relative_to(self.root.resolve()):
                raise ValueError(tr('Library assets must be inside their library folder.'))
        if not re.fullmatch(r"[A-Z_][A-Z0-9_]*", self.model_variable):
            raise ValueError(tr('KiCad path variables must contain uppercase letters, digits or underscores.'))
        content = self.symbols.read_text(encoding="utf-8")
        if not content.lstrip().startswith("(kicad_symbol_lib"):
            raise ValueError(tr("'{p0}' is not a KiCad symbol library.", p0=self.symbols.name))

    @property
    def symbol_name(self):
        return self.symbols.stem

    @property
    def footprint_name(self):
        return self.footprints.stem

    @property
    def logo_assets(self):
        return self.root / "assets" / "logos"

    def model_reference(self, filename):
        relative = (self.models / filename).relative_to(self.root).as_posix()
        return "${" + self.model_variable + "}/" + relative

    def to_dict(self):
        return {key: asdict(self.git) if key == "git" else str(value) for key, value in self.__dict__.items()}

    @classmethod
    def from_dict(cls, data):
        return cls(data["name"], *(Path(data[key]).expanduser().resolve() for key in ("root", "symbols", "footprints", "models")), data["model_variable"], GitSettings(**data.get("git", {})))


AI_MODELS = ("gpt-5.4-mini", "gpt-5.5")
AI_REASONING = ("none", "low", "medium", "high", "xhigh")


@dataclass(frozen=True)
class AISettings:
    auto_match_pin_modes: bool = False
    model: str = "gpt-5.4-mini"
    reasoning_effort: str = "medium"
    minimum_confidence: int = 95

    def validate(self):
        if type(self.auto_match_pin_modes) is not bool:
            raise ValueError("Invalid AI automatic matching setting")
        if self.model not in AI_MODELS or self.reasoning_effort not in AI_REASONING:
            raise ValueError("Unsupported AI model or reasoning effort")
        if type(self.minimum_confidence) is not int or not 0 <= self.minimum_confidence <= 100:
            raise ValueError("Minimum AI confidence must be between 0 and 100 percent")


@dataclass
class AppSettings:
    language: str = "English"
    dark_mode: bool = True
    libraries: list = field(default_factory=list)
    active_root: str = ""
    ai: AISettings = field(default_factory=AISettings)

    @property
    def active_library(self):
        return next((library for library in self.libraries if str(library.root) == self.active_root), self.libraries[0] if self.libraries else None)

    def validate(self, *, selection_only=False):
        self.ai.validate()
        if self.language not in LANGUAGES:
            raise ValueError(tr("Select a supported language."))
        roots, names = set(), set()
        for library in self.libraries:
            if not selection_only or library == self.active_library:
                library.validate()
            root = os.path.normcase(str(library.root))
            if root in roots or library.name.casefold() in names:
                raise ValueError(tr('Library names and folders must be unique.'))
            roots.add(root)
            names.add(library.name.casefold())
        if self.libraries and self.active_root not in {str(lib.root) for lib in self.libraries}:
            self.active_root = str(self.libraries[0].root)


class SettingsStore:
    def __init__(self, path=None):
        if path is None:
            override = os.environ.get("APIUM_MANAGER_CONFIG")
            if override:
                path = Path(override)
            else:
                base = Path(os.environ.get("APPDATA", Path.home() / ".config"))
                path = base / "ApiumLibraryManager" / "settings.json"
        self.path = Path(path)

    def load(self):
        if not self.path.exists():
            settings = AppSettings()
            # Conventional sibling checkout; no absolute installation paths saved in code.
            sibling = REPO_ROOT.parent / "apium-kicad-library"
            if sibling.is_dir():
                try:
                    library = LibraryPaths.discover(sibling)
                    settings.libraries = [library]
                    settings.active_root = str(library.root)
                except ValueError:
                    pass
            return settings
        data = json.loads(self.path.read_text(encoding="utf-8"))
        settings = AppSettings(
            language=data.get("language", "English"), dark_mode=bool(data.get("dark_mode", True)),
            libraries=[LibraryPaths.from_dict(item) for item in data.get("libraries", [])],
            active_root=data.get("active_root", ""),
            ai=AISettings(**data.get("ai", {})),
        )
        if settings.language not in LANGUAGES: settings.language = "English"
        return settings

    def save(self, settings, *, selection_only=False):
        settings.validate(selection_only=selection_only)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"version": 2, "language": settings.language, "dark_mode": settings.dark_mode,
                   "active_root": settings.active_root, "libraries": [lib.to_dict() for lib in settings.libraries],
                   "ai": asdict(settings.ai)}
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.path.parent, delete=False) as stream:
                json.dump(payload, stream, indent=2)
                temporary = Path(stream.name)
            os.replace(temporary, self.path)
        finally:
            if temporary is not None and temporary.exists(): temporary.unlink()


_selected = None
_operation_library = ContextVar("apium_operation_library", default=None)

def set_active_library(library):
    global _selected
    _selected = library


def get_library():
    library = _operation_library.get() or _selected
    if library is None:
        raise ValueError(tr('Select a library in Settings before using library operations.'))
    return library


@contextmanager
def library_scope(library):
    token = _operation_library.set(library)
    try:
        yield library
    finally:
        _operation_library.reset(token)


def library_worker(method):
    from functools import wraps
    @wraps(method)
    def run(self, *args, **kwargs):
        with library_scope(self.library):
            return method(self, *args, **kwargs)
    return run
