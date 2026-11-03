# Apium KiCad Library Manager
Is a standalone GUI for managing KiCad libraries in a [JLC Parts](https://jlcpcb.com/parts) or [LCSC](https://www.lcsc.com/) based workflow. It is designed to maintain libraries as shared git-repositories across multiple users and aims to make adding components as easy as entering their `LCSC` number.

![](docs/assets/apium_kicad_library_manager.gif)

### Setup and run
[Python 3.10](https://www.python.org/downloads/) or newer is required.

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

Installing the package also provides `apium-library-manager` and `apium-add-part` commands. Setup creates `.venv` and installs the application there.

### Usage

- [How to Add Parts](docs/how-to-add-parts.md)
- [How to Edit Parts](docs/how-to-edit-parts.md)
- [How to Change/Remap Pins and Pads](docs/how-to-change-remap-pins-and-pads.md)
- [Extras and PCB Logo Footprints](docs/how-to-add-pcb-logos.md)
- [Portable Library Data](docs/library-portability.md)
- [OpenAI Pin Matching](docs/ai-pin-matching.md)
- [How to Use the Git integration](docs/how-to-use-git-integration.md)
- [Language Settings and Translations](docs/language-settings.md)

### Tests and packaging
```bash
python -m unittest discover -s src/tests -v
python -m compileall -q src
```

Run `./scripts/build.ps1` on Windows or `bash scripts/build.sh` on macOS/Linux after setup. The build embeds application code, Qt and resources in one executable. Libraries and preferences stay external. All local staging files, PyInstaller intermediates and setuptools metadata are written under `build/`.

The executable in `dist/` is named `Apium_KiCad_Library_Manager_<platform>_<architecture>`, where platform is `win`, `mac` or `linux`, and architecture is `amd64` or `arm64`. Windows adds `.exe`; macOS and Linux use no extension. Build on the target operating system and architecture; these scripts do not cross-compile. On macOS, this output is a standalone executable rather than an `.app` bundle.

Pushing a tag to GitHub runs the [binary release workflow](.github/workflows/release.yml). It builds Windows AMD64, macOS AMD64/ARM64 and Ubuntu AMD64/ARM64, checks the native executables, and publishes a complete GitHub Release with download archives and SHA-256 checksums. See [Release builds](docs/release-builds.md) for tagging, manual validation runs and platform details.


### License
`Apium KiCad Library Manager` is licensed under the GNU Affero General Public [License](LICENSE) version 3.
