"""UTF-8 GUI catalogs; translate display text without changing KiCad data."""
from functools import lru_cache
import json
from pathlib import Path
import sys

LANGUAGES = {
    "English": ("en", "English"),
    "Mandarin": ("zh_CN", "中文（简体）"),
    "Spanish": ("es", "Español"),
    "German": ("de", "Deutsch"),
}
_language = "English"


def catalog_directory():
    root = Path(sys._MEIPASS) if getattr(sys, "frozen", False) else Path(__file__).resolve().parents[1]
    directory = root / "resource" / "localization"
    if not directory.is_dir():
        directory = Path(sys.prefix) / "share" / "apium_library_manager" / "localization"
    return directory


@lru_cache(maxsize=4)
def catalog(language):
    code = LANGUAGES[language][0]
    return json.loads((catalog_directory() / f"{code}.json").read_text(encoding="utf-8"))


def set_language(language):
    global _language
    if language not in LANGUAGES:
        raise ValueError(f"Unsupported language: {language}")
    catalog(language)  # Fail before replacing the current language if resources are missing.
    _language = language


def tr(source, **values):
    """Translate a source template, then substitute its named runtime values."""
    translated = catalog(_language).get(source, source)
    return translated.format(**values) if values else translated


def display_name(value):
    """Translate known property/geometry names at the point of display only."""
    names = {"symbol": "Symbol", "footprint": "Footprint", "model": "3D Model",
             "manufacturer": "Manufacturer", "mpn": "MPN", "package": "Package",
             "datasheet": "Datasheet", "JLC-Avbl": "JLC Availability",
             "Odoo-ID": "Legacy property", "Part-Nr.": "MPN", "FT Rotation Offset": "FT Rotation Offset"}
    return tr(names.get(value, value))


def display_property_value(key, value):
    return tr(value) if key == "JLC-Avbl" else value


def install_language(app, language):
    """Install translations for Qt's standard buttons, menus and file dialogs."""
    from PyQt5.QtCore import QLocale, QTranslator, Qt

    class StandardTranslator(QTranslator):
        def __init__(self, parent):
            super().__init__(parent)
            self.messages = catalog(language)

        def isEmpty(self):
            return False

        def translate(self, context, source, disambiguation=None, n=-1):
            # Restrict translations to Qt contexts; application data never passes here.
            if not context.startswith("Q"):
                return ""
            translated = self.messages.get(source)
            return translated if translated is not None else ""

    set_language(language)
    old = getattr(app, "_apium_translator", None)
    if old is not None:
        app.removeTranslator(old)
        old.deleteLater()
    old_base = getattr(app, "_apium_qt_translator", None)
    if old_base is not None:
        app.removeTranslator(old_base)
        old_base.deleteLater()
    base = QTranslator(app)
    if base.load(str(catalog_directory() / f"qtbase_{LANGUAGES[language][0]}.qm")):
        app.installTranslator(base)
    app._apium_qt_translator = base
    translator = StandardTranslator(app)
    app.installTranslator(translator)
    app._apium_translator = translator
    # Keep the system file picker, including its native appearance and language.
    app.setAttribute(Qt.AA_DontUseNativeDialogs, False)
    QLocale.setDefault(QLocale(LANGUAGES[language][0]))
