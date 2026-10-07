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
Open Settings in the top toolbar next to the library selector. Add library folders, then select the active library in the dropdown.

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

### Optional Git collaboration

Select a library in Settings and open **Library Git Settings** to enable Git, choose the remote and working branch, enter your author name/email, and select automatic or manual synchronization. Existing libraries keep Git disabled until you enable it. Git and Git LFS are installed separately; the dialog provides installation links, an executable path and a tools check. Libraries without Git remain usable.

**Download library via Git** accepts HTTPS and SSH repository URLs, including `git@host:team/library.git`. Choose a destination that does not already exist. Leave the branch blank to use the remote default. HTTPS uses your installed credential helper; SSH uses existing keys or an agent. Unknown SSH host fingerprints require explicit confirmation. Passwords, tokens and private keys are not stored in application settings.

With Git enabled, completed imports, edits, removals and geometry changes create local commits, including offline and in manual synchronization mode. Enabling Git also adds hidden `ApiumPartId` properties in a separate commit. Native KiCad files remain the source of truth. Remote changes are prepared in a detached temporary worktree; the application does not create user branches or force-push.

The main toolbar provides **Pull updates** and **Push changes** for the selected library. Pull integrates remote changes without publishing yours. Push integrates first, then publishes. Automatic mode synchronizes all enabled, unpaused libraries while the app is open, after local GUI edits and every five minutes. Temporary network failures retry after one, five and fifteen minutes; other failures wait for a manual retry or a settings change.

Conflicts show the previous value, your change and the remote authors. Independent property changes are combined automatically. Pin/pad/model geometry is checked as a group, with read-only symbol and footprint comparisons. Model conflicts identify the changed file and authors; an embedded 3D viewer is deferred. **Decide later** preserves the conflict operation and pauses writing to that library. **Abort synchronization** preserves your original local commits. Other libraries remain usable.

Unsaved part edits delay applying remote changes. Pause synchronization before working in the console; external staged or modified files, branch changes and running Git operations block automatic writes. The checkout remains usable with normal Git tools. Submodules and symbolic links are not supported in managed Git libraries. The registered library must be the repository root.

Library edits are prepared and validated before replacing active files. Recovery journals, backups and temporary integration worktrees live outside tracked assets under `ApiumLibraryManager/repositories` in the application settings area. After an interrupted operation, use **Recover interrupted operation** in the per-library settings. Recovery stops if files or the index changed externally. Do not delete Git lock files to bypass an active operation. `APIUM_MANAGER_STATE_ROOT` can override the state location for isolated tests or managed deployments.


## Importing and editing
The Add tab finds LCSC/JLCPCB parts and imports their EasyEDA Standard symbols, footprints and optional STEP models using the manager's own HTTP client and conversion code. Online geometry replacements use the same importer. Local `.kicad_sym`, `.kicad_mod`, STEP/STP and supported model files can be imported without the online converter.

Unsupported or malformed geometry produces an error rather than silently dropping electrical pads or pins. SVG arcs and Bezier paths are flattened to polylines; this is an approximation of curved drawing geometry. A missing optional STEP model is reported as a warning and does not prevent importing symbol and footprint data. The importer currently targets EasyEDA Standard data, not EasyEDA Pro.

In Edit, **Edit Pads/Pins** provides the editable columns **Pin Number | Pin Name | Pin Mode | Mapped Pad**, including all twelve KiCad electrical pin modes. Double-click pin numbers in the symbol preview or pads in the footprint preview to edit numbers. KiCad connects pins to pads by number, so matching a pad sets the symbol pin number. Renaming a mapped pad updates its linked pin. Number swaps are supported, and conflicting final numbers are rejected.

Windows and dialogs can be resized and maximized. Their original start sizes are minimum sizes.

**Pin Mode Matching** opens after **Add & Edit** when the imported symbol has an `unspecified` pin, or from the button below **Edit Pads/Pins**. Review the zoomable symbol preview, choose a component category and inspect clickable recommendations with explanations and source links. Exact datasheet profiles take precedence over category and name rules. Ambiguous pins retain `unspecified` until you choose a mode. Existing types and manual decisions are protected from automatic changes.

**Help** explains all twelve types. **Copy LLM Prompt** copies an English research prompt containing the exact component metadata and actual pin entries. **Reset** restores the types present when the dialog opened. **Save** writes exactly one selected type per pin occurrence, even if some pins remain unresolved. Closing the dialog discards its pending changes; the completed import remains saved. Metadata drafts in the Edit tab are preserved. See [matching rules and profile maintenance](docs/pin-mode-matching.md).


### Tests and packaging
```bash
python -m unittest discover -s src/tests -v
python -m compileall -q src
```

Run `./scripts/build.ps1` on Windows or `bash scripts/build.sh` on macOS/Linux after setup. The build embeds application code, Qt and resources in one executable. Libraries and preferences stay external. All local staging files, PyInstaller intermediates and setuptools metadata are written under `build/`.

The executable in `dist/` is named `Apium_KiCad_Library_Manager_<platform>_<architecture>`, where platform is `win`, `mac` or `linux`, and architecture is `amd64` or `arm64`. Windows adds `.exe`; macOS and Linux use no extension. Build on the target operating system and architecture; these scripts do not cross-compile. On macOS, this output is a standalone executable rather than an `.app` bundle.


### License
`Apium KiCad Library Manager` is licensed under the GNU Affero General Public [License](LICENSE) version 3.
