# Apium KiCad Library Manager

Apium KiCad Library Manager is a standalone desktop application for maintaining shared KiCad component libraries. It is designed for small and medium-sized engineering teams that want a consistent parts library across projects and throughout their company.

Import components by their LCSC number, review and correct their data, and share the resulting library through Git. The application supports [JLCPCB Parts](https://jlcpcb.com/parts) and [LCSC](https://www.lcsc.com/) workflows, local custom components, and reusable PCB logos.

![Apium KiCad Library Manager in use](docs/assets/apium_kicad_library_manager.gif)

### Main benefits
- **One team, one library** - Consistent parts across every engineer in every project
- **Fix once, reuse everywhere** - Share corrections/modifications easily
- **Version history** - Track and sync changes with Git (no manual cli interaction required)
- **Custom parts** - Keep your own custom components in the same library
- **Logos and Graphics** - Reusable artwork, generate multiple sizes and layers automatically


### Setup and run
[Python 3.10](https://www.python.org/downloads/) or newer and [Task v3](https://taskfile.dev/docs/installation) are required for the Taskfile workflow.

| Command | Action |
| --- | --- |
| `task setup` | Create `.venv` and install missing application/build dependencies only if needed. |
| `task run` | Start the application. |
| `task test` | Run all tests with Qt in offscreen mode. |
| `task build` | Create a native distributable binary for the current OS and architecture in `dist/`. |
| `task dev` | Run all tests, then start the application if they pass. |

Each task reuses the existing `.venv`. A quick local check skips setup when the application and its dependencies are already installed; pip only runs when the environment or required packages are missing. Manual activation is not required. Builds target the current operating system and architecture. To explicitly refresh dependencies after changing `pyproject.toml`, use `task --force setup`.

---

**Alternatively, the existing setup scripts work without Task:**

> **Windows:**
> ```powershell
> ./scripts/setup.ps1
> ./.venv/Scripts/python.exe src/main.py
> ```

---

> **Linux/macOS:**
> ```bash
> bash scripts/setup.sh
> .venv/bin/python src/main.py
> ```

### Usage
- [How to Add Parts](docs/how-to-add-parts.md)
- [How to Edit Parts](docs/how-to-edit-parts.md)
- [How to Change/Remap Pins and Pads](docs/how-to-change-remap-pins-and-pads.md)
- [Extras and PCB Logo Footprints](docs/how-to-add-pcb-logos.md)
- [Portable Library Data](docs/library-portability.md)
- [OpenAI Pin Matching](docs/ai-pin-matching.md)
- [How to Use the Git Integration](docs/how-to-use-git-integration.md)
- [Language Settings and Translations](docs/language-settings.md)


### License
`Apium KiCad Library Manager` is licensed under the [GNU Affero General Public License, version 3](LICENSE).
