# Native conversion implementation

The manager's conversion code is in `scripts/apium_lib/easyeda_importer.py` and `svg_geometry.py`. It uses Python's standard-library HTTP and JSON support and emits KiCad S-expressions directly. No external converter is installed, imported, or bundled.

The EasyEDA Standard field layout, product/component lookup sequence and STEP endpoint were studied in the former JLC2KiCad reference checkout, revision `88efd564a45a38db62be7d439458fb49138b0d7e`. That project was originally authored by TousstNicolas and is MIT-licensed. This is an acknowledgement of the reference implementation; the new modules are implemented and maintained in this manager repository rather than copied as a vendored converter package.

KiCad format references:

- https://dev-docs.kicad.org/en/file-formats/sexpr-footprint/index.html
- https://dev-docs.kicad.org/en/file-formats/sexpr-symbol-lib/index.html

The converter handles symbol pins, rectangles, circles/ellipses, text, polygons and SVG paths; footprint pads (including custom polygons and slots), tracks, circles, rectangles, holes, vias, regions and text; and optional STEP models with their transforms. Multi-unit symbol records and multiple STEP references are supported. Unknown electrical geometry is rejected. Curves are approximated by sampled polylines.

Live conversion checks during migration succeeded for C25804 (resistor), C8491 (MOSFET), C21404 (dual logic buffer), and C431633 (64-pin STM32). Offline tests cover malformed geometry, SVG paths, model generation, polygon pads and library routing. This does not establish compatibility with every EasyEDA part or with EasyEDA Pro.
