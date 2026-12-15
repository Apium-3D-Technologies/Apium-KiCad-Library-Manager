# How to Edit Parts

## Find and edit a part

1. Select the target library in the toolbar and open **Edit**.
2. Enter a search term and select a component from the results. **Auto Search** updates the results while typing; use **Search** to refresh manually.
3. Change the component properties, such as MPN, value, reference, footprint, package, datasheet, manufacturer or description.
4. Use the adjacent **Fetch** buttons to retrieve available metadata for the component's LCSC number.
5. Click **Save Changes** to write the properties and model transform.

When changing the selection or search, choose **Save**, **Discard** or **Cancel** for pending edits. If the library changed externally, refresh the search and reselect the part before editing. A late **Fetch** response leaves a newly selected part and manually edited fields alone.

In the Edit and Remove lists, click the LCSC number or press **Ctrl+C** to copy it. Click **Open JLC Parts** or press **Enter** to open the supplier search. Both actions are also available from the context menu. Duplicate markers include matches outside the current filter.

## Search by identifiers and electrical values

Edit and Remove search across symbol names, LCSC numbers, MPNs, manufacturers,
values, packages, descriptions and keywords. Every term must match, but terms
can match different fields: `Murata 10uF 0603` or `HCTL HC-MX3`.
Exact identifiers appear first. Punctuation in part numbers is literal.

Electrical values are compared by quantity: `100nF` matches `0.1uF`, `0.1µF`
and `0.1μF`; `1mH` matches `1000uH`; `4k7` matches `4.7kΩ`. Resistance accepts
`Ω`, `Ω`, `Ohm`, `ohm` and `O`. Voltage, current, frequency and power also
support SI prefixes. Prefix case matters: `10MO` is ten megaohms, while `10mO`
is ten milliohms. Unqualified package numbers such as `0603` stay text.

Imports and property edits maintain KiCad's `ki_keywords` from LCSC, MPN,
value, manufacturer and Search terms, including electrical spelling variants.
Existing free keywords are retained. Click the Value label to edit additional
Search terms, then save the part. KiCad uses its own text matching; reload an
externally changed library before checking its symbol chooser.

To preview keywords for an existing registered library, run:

```powershell
./.venv/Scripts/python.exe scripts/update_search_keywords.py --library Apium
```

Append `--apply` to save in one transaction and, with manager Git integration
enabled, one local commit. A folder can be supplied instead of a registered
name; register the library to use its saved Git configuration. Repeating the
command without property changes does not modify files or create another commit.

## Replace geometry

Use **Symbol**, **Footprint** or **3D Model** to replace the corresponding geometry. Search for another LCSC part, or use **Browse...** to select a local file, then confirm with **OK**.

Replacing a symbol keeps its properties, including custom fields. Replacing a footprint preserves its existing model links and transforms. Review the affected parts before confirming a change to a shared footprint.

Local replacements accept `.kicad_sym` symbols, `.kicad_mod` footprints and `.step`, `.stp` or `.wrl` models. Online replacements use the same EasyEDA Standard importer as adding parts; see [import limitations](how-to-add-parts.md#import-limitations).

## Adjust the model and assembly rotation

In **3D Model Transform**, adjust the X/Y/Z offsets and rotations. **Use mm** and **Use Inch** switch the offset units and convert the displayed values. Use **JLC Rotation** to edit the assembly rotation offset, then click **Save Changes**.

The transform controls edit the first model of a local footprint. After changing the footprint reference, save the new link to load its model. You can save component properties even when the footprint has no model.

## Edit pins and pads

Open **Edit Pads/Pins** to change pin numbers, names, electrical types and pad mapping. **Pin Mode Matching** helps review electrical types using component categories and datasheet profiles. See [How to Change/Remap Pins and Pads](how-to-change-remap-pins-and-pads.md).

## Window layout

Windows and dialogs can be resized and maximized. Their original start sizes are minimum sizes.
