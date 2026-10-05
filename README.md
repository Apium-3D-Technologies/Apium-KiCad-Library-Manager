# Apium KiCad Library Manager
Is a standalone GUI for managing KiCad libraries in a [JLC Parts](https://jlcpcb.com/parts) or [LCSC](https://www.lcsc.com/) based workflow. It is designed to maintain libraries as shared git-repositories across multiple users and aims to make adding components as easy as entering their `LCSC` number.

![](docs/assets/apium_kicad_library_manager.gif)

### Setup and run
[Python 3.10](https://www.python.org/downloads/) or newer is required.

**Windows:**
```powershell
./scripts/setup.ps1
./.venv/Scripts/python.exe src/main.py
```

---

**Linux/macOS:**
```bash
bash scripts/setup.sh
.venv/bin/python src/main.py
```

Installing the package also provides `apium-library-manager` and `apium-add-part` commands. Setup creates `.venv` and installs the application there.


### Settings and multiple libraries
Open the settings button in the top-right corner. Add library folders, then select the active library in the dropdown immediately to the left of Settings.

Choose **English**, **中文（简体）** (Mandarin, simplified Chinese), **Español** or **Deutsch** under Language and save to apply the GUI language immediately. The preference is retained across launches. Translation catalogs are UTF-8 JSON files in `resource/localization` (`en.json`, `zh_CN.json`, `es.json`, `de.json`). Each English source template maps to its translated text; retain named placeholders such as `{p0}`, HTML markup and file extensions when editing a translation. KiCad property keys, electrical pin types, units and component data retain their original stored values.

The `qtbase_de.qm` and `qtbase_es.qm` files provide additional standard Qt dialog translations from Qt 5.15.2, as distributed with PyQt5-Qt5. Their license notices are in `resource/localization/LICENSE.qt`. Application catalogs also translate standard Qt controls, including simplified Chinese.

**A library folder contains:**
```text
my-library/
  symbols/MyLibrary.kicad_sym
  footprints/MyLibrary.pretty/
  3dmodels/
```

A `.kicad_sym` file and `.pretty` directory directly inside the folder are also supported. Folder discovery expects one of each. The settings table allows explicit paths when a folder has multiple candidates. All asset paths must be inside the registered library folder. Display name and KiCad path variable can be edited independently.

Configure the displayed path variable in KiCad to point to the corresponding library root. The path variable name is the symbol-library name in uppercase plus `_LIB`. Footprint references use the actual `.pretty` folder name.

Settings are stored outside the repositories in `%APPDATA%/ApiumLibraryManager/settings.json` on Windows or `~/.config/ApiumLibraryManager/settings.json` elsewhere. Set `APIUM_MANAGER_CONFIG` to override this location.


## Importing and editing
The Add tab finds LCSC/JLCPCB parts and imports their EasyEDA Standard symbols, footprints and optional STEP models using the manager's own HTTP client and conversion code. Online geometry replacements use the same importer. Local `.kicad_sym`, `.kicad_mod`, STEP/STP and supported model files can be imported without the online converter.

Unsupported or malformed geometry produces an error rather than silently dropping electrical pads or pins. SVG arcs and Bezier paths are flattened to polylines; this is an approximation of curved drawing geometry. A missing optional STEP model is reported as a warning and does not prevent importing symbol and footprint data. The importer currently targets EasyEDA Standard data, not EasyEDA Pro.

In Edit, **Edit Pads/Pins** provides the editable columns **Pin Number | Pin Name | Pin Mode | Mapped Pad**, including all twelve KiCad electrical pin modes. Double-click pin numbers in the symbol preview or pads in the footprint preview to edit numbers. KiCad connects pins to pads by number, so matching a pad sets the symbol pin number. Renaming a mapped pad updates its linked pin. Number swaps are supported, and conflicting final numbers are rejected.

Windows and dialogs can be resized and maximized. Their original start sizes are minimum sizes.


### Tests and packaging
```bash
python -m unittest discover -s src/tests -v
python -m compileall -q src
```

Run `./scripts/build.ps1` on Windows or `bash scripts/build.sh` on macOS/Linux after setup. The build embeds application code, Qt and resources in one executable. Libraries and preferences stay external. All local staging files, PyInstaller intermediates and setuptools metadata are written under `build/`.

The executable in `dist/` is named `Apium_KiCad_Library_Manager_<platform>_<architecture>`, where platform is `win`, `mac` or `linux`, and architecture is `amd64` or `arm64`. Windows adds `.exe`; macOS and Linux use no extension. Build on the target operating system and architecture; these scripts do not cross-compile. On macOS, this output is a standalone executable rather than an `.app` bundle.


### License
`Apium KiCad Library Manager` is licensed under the GNU Affero General Public [License](LICENSE) version 3.
