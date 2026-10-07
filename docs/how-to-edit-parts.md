# How to Edit Parts

## Find and edit a part

1. Select the target library in the toolbar and open **Edit**.
2. Enter a search term and select a component from the results. **Auto Search** updates the results while typing; use **Search** to refresh manually.
3. Change the component properties, such as MPN, value, reference, footprint, package, datasheet, manufacturer, description or Odoo ID.
4. Use the adjacent **Fetch** buttons to retrieve available metadata for the component's LCSC number.
5. Click **Save Changes** to write the properties and model transform.

If the library changed while you were editing, reload the part before saving.

## Replace geometry

Use **Symbol**, **Footprint** or **3D Model** to replace the corresponding geometry. Search for another LCSC part, or use **Browse...** to select a local file, then confirm with **OK**.

Local replacements accept `.kicad_sym` symbols, `.kicad_mod` footprints and `.step`, `.stp` or `.wrl` models. Online replacements use the same EasyEDA Standard importer as adding parts; see [import limitations](how-to-add-parts.md#import-limitations).

## Adjust the model and assembly rotation

In **3D Model Transform**, adjust the X/Y/Z offsets and rotations. **Use mm** and **Use Inch** switch the offset units and convert the displayed values. Use **JLC Rotation** to edit the assembly rotation offset, then click **Save Changes**.

## Edit pins and pads

Open **Edit Pads/Pins** to change pin numbers, names, electrical types and pad mapping. **Pin Mode Matching** helps review electrical types using component categories and datasheet profiles. See [How to Change/Remap Pins and Pads](how-to-change-remap-pins-and-pads.md).

## Window layout

Windows and dialogs can be resized and maximized. Their original start sizes are minimum sizes.
