# How to Add Parts

Select the target library in the toolbar before importing a part. If no library is configured yet, follow the settings instructions below. To download a shared library, see [How to Use the Git integration](how-to-use-git-integration.md).

The Add tab finds LCSC/JLCPCB parts and imports their EasyEDA Standard symbols, footprints and optional STEP models using the manager's own HTTP client and conversion code. Online geometry replacements use the same importer. Local `.kicad_sym`, `.kicad_mod`, STEP/STP and supported model files can be imported without the online converter.

## Settings and multiple libraries
Open Settings in the top toolbar next to the library selector. Add library folders, then select the active library in the dropdown.

For the GUI language and translation catalogs, see [Language Settings and Translations](language-settings.md).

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

## Add an online part

1. Open the **Add** tab, enter an LCSC number, manufacturer part number or part link, and click **Search**.
2. Review the returned component details, **Value** and **Reference**.
3. If you need geometry from another LCSC part, use **Select Geometries** to choose the symbol, footprint and model sources.
4. Click **Add** to import, or **Add & Edit** to import and open the part in the Edit tab. Confirm any duplicate or footprint-patching prompts after reviewing them.

If the downloaded footprint has unnumbered pads, **Auto-Match** numbers them spatially, **Add As-Is** keeps them unnumbered, and **Cancel** aborts the import. Review the resulting pin-to-pad connections with [How to Change/Remap Pins and Pads](how-to-change-remap-pins-and-pads.md).

After **Add & Edit**, **Pin Mode Matching** opens if the symbol contains unspecified electrical pin types. See [How to Change/Remap Pins and Pads](how-to-change-remap-pins-and-pads.md#pin-mode-matching) for this dialog and [How to Edit Parts](how-to-edit-parts.md) for metadata and geometry changes.

## Import local files

1. In the **Add** tab, click **Import Manually...**.
2. Select a KiCad symbol file (`.kicad_sym`) and footprint file (`.kicad_mod`). Optionally select a STEP/STP model.
3. Enter the required **MPN** and review the manufacturer, description and reference.
4. Click **OK** to import into the selected library.

Imports require an unused part ID and footprint name. Different MPNs can produce the same ID when punctuation is converted to underscores. To change geometry on an existing part, use [Edit](how-to-edit-parts.md#replace-geometry).

## Import limitations

Unsupported or malformed geometry produces an error rather than silently dropping electrical pads or pins. SVG arcs and Bezier paths are flattened to polylines; this is an approximation of curved drawing geometry. A missing optional STEP model is reported as a warning and does not prevent importing symbol and footprint data. The importer currently targets EasyEDA Standard data, not EasyEDA Pro.
