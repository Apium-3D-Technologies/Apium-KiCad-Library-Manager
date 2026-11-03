# PCB logos and Extras

Open **Extras**, immediately to the right of **Edit**, and choose **Add PCB Logo**. The tool opens its own resizable window for the active library. It works offline without an installed KiCad or Inkscape application.

## Import one logo

1. In **New logo**, use **Choose image** to open the native system file picker, or drop one SVG, PNG, JPG/JPEG, DXF or BMP file anywhere in the logo window. Dropping from **Logo library** switches to **New logo** automatically.
2. Enter your own **Logo name**, description and search terms. The name becomes the readable part of every generated footprint name; unsafe filename characters become underscores. The generated names are shown before saving.
3. Compare **Original image**, **Converted motif** and **PCB preview**. Automatic foreground selection uses brightness, or alpha for white artwork on a transparent background. You can explicitly select brightness/alpha, change the threshold, invert foreground/background, and choose quality. Empty outer margins are cropped by default; uncheck cropping to retain the original canvas.
4. Select sizes and material/side checkboxes. A size is the longest side in millimetres; the aspect ratio is preserved. The initial eight sizes are **3, 5, 7.5, 10, 15, 20, 25, 30 mm**, with only **F.SilkS** selected. Add your own sizes and uncheck unwanted ones. **Save as library default** explicitly saves the checked size list for all users of this library.
5. Select a planned footprint in the preview selector. The preview reports width/height and the approximate source detail grid at that size. Select a higher quality or improve the source when small details are missing.
6. Click **Create logo family**. Previewing and changing controls do not write library files. Conversion runs in the background and can be cancelled by closing the dialog. Saving finishes or rolls back atomically before closing.

Each material/side checkbox creates a separate set of sizes. Eight sizes and two selected combinations create sixteen footprints. Choices are front/back silkscreen, covered copper, exposed copper with a matching mask opening, and mask opening only. Mask graphics represent **openings**, not solder mask material. Copper artwork has no net. Exposed-copper and mask contours coincide, with no automatic mask expansion. The PCB preview looks at the front of the board; back artwork is mirrored so it is readable from the back after placement.

## Find and maintain saved families

**Logo library** searches family names, descriptions, search terms, sizes and layer names. Select a family to see its saved footprints and the actual stored artwork. Manually modified or missing footprints are marked in the table. Logos are pure footprints, so they do not create fake schematic components in Add/Edit search.

- **Add sizes / layers** generates only missing combinations from the saved contours. It does not rerender the source or depend on fonts installed on the current machine. Existing combinations, including manually edited footprints, are skipped.
- **Delete selected variants** removes the checked footprints and their recipes after listing the affected files. The family and original source remain available even after its last variant is deleted.
- **Delete family and sources** removes its variants, original source and stored contours after confirmation. Symbol references in the selected library prevent deletion of referenced logo footprints.

The family name, source and conversion are immutable. To change the logo, delete the family and import a new one. There is no source replacement or silent regeneration of existing footprints.

## Native KiCad footprint integration

Generated files stay directly inside the existing `.pretty` folder, for example:

```text
Logo_MyLogo_10x6mm_F_SilkS.kicad_mod
Logo_MyLogo_10x6mm_B_CuMask.kicad_mod
```

Names always include the user-supplied name part, width × height of the selected reference area, and side/material. Decimal points are language-independent, with up to three decimal places. **Logo** and the supplied search terms are included in native footprint tags, so KiCad's footprint chooser can find them. Footprints are board-only, excluded from BOM/position exports, and contain filled graphic polygons rather than electrical pads. Reference and value text are hidden.

The output targets KiCad 9 and 10. SVG/DXF are rendered to the selected quality, then all input formats use the same hole-aware contour extraction. The footprints contain real vector polygons; this workflow does not preserve an SVG's original Bézier curves. Sources with unsupported SVG effects, external resources, non-standalone DXF references, or unsupported/3D DXF entities must be simplified first. Text uses installed fonts and requires preview confirmation before import. Inputs are limited to 32 MB and raster inputs to 32 megapixels; conversion quality caps rendering at 1024, 2048 or 4096 pixels on the longest side.

## Library storage and Git

Originals, immutable normalized contours, preview and per-variant recipes are versioned under:

```text
assets/logos/presets.json
assets/logos/<family-id>/logo.json
assets/logos/<family-id>/source.<format>
assets/logos/<family-id>/geometry.json
assets/logos/<family-id>/preview.png
assets/logos/<family-id>/variants/<variant-id>.json
```

Library detection and the existing symbol file are unchanged. A folder is created only when saving a family or presets. Ordinary component edits copy the lightweight manifests, but do not copy or hash unchanged logo source/contour files.

Each import, variant addition, deletion or preset update uses one recoverable transaction and one local commit when Git is enabled. Existing synchronization mode and Git LFS attributes apply. Independent size additions merge automatically. Family deletion against concurrent additions, source/ownership changes, and overlapping variant edits require one grouped **Logo family changes** decision. Validation prevents orphaned managed footprints or missing sources. Externally edited footprints use the existing **Review library changes** workflow before another write.

The first import adds scoped `.gitattributes` rules: `assets/logos/** -text` preserves source bytes, and generated `Logo_*.kicad_mod` files in this library use LF endings. Existing Git LFS filters remain in effect. These rules keep integrity hashes stable when teammates use different `core.autocrlf` settings.

Logo operations also keep the nested `assets/logos/` tree eligible for Git tracking, including libraries that ignore every file unless explicitly allowed. Necessary `.gitignore` changes are part of the same recoverable transaction and commit as the logo operation. Saving size presets applies the same storage rules, even before the first family exists. See [Portable Library Data](library-portability.md) for moving or cloning a library to another computer.

## Verification

Run `python -m unittest discover -s src/tests -p 'test_logo*.py' -v` for contour, family, GUI and real two-client Git tests. Native SVG export is exercised automatically when KiCad 9/10 is installed at the usual Windows path. Set `KICAD_CLI_9` or `KICAD_CLI_10` to the respective executable to test another installation or operating system. Missing versions are reported as skipped tests.
