# How to Change/Remap Pins and Pads

## Open the mapping dialog

1. Select the library, open **Edit**, search for the part and select it.
2. Check that its footprint reference points to an existing footprint in the selected library.
3. Click **Edit Pads/Pins**.

## Change numbers, names and mapping

In Edit, **Edit Pads/Pins** provides the editable columns **Pin Number | Pin Name | Pin Mode | Mapped Pad**, including all twelve KiCad electrical pin modes. Double-click pin numbers in the symbol preview or pads in the footprint preview to edit numbers. KiCad connects pins to pads by number, so matching a pad sets the symbol pin number. Renaming a mapped pad updates its linked pin. Number swaps are supported, and conflicting final numbers are rejected.

1. Select a row to highlight its pin and mapped pad in the previews.
2. Edit **Pin Number**, **Pin Name** or **Mapped Pad** in the table, and choose an electrical type in **Pin Mode**.
3. To rename a pad, double-click it in the footprint preview. To renumber a pin, double-click it in the symbol preview.
4. Review the final numbers and connections, then click **OK** to save. **Cancel** discards the dialog changes.

Changing a pin number rematches it to a pad with that number, or leaves it unmapped if no matching pad exists. Renaming a mapped pad also renumbers its linked pin. For number swaps, finish all changes before confirming so that the final numbers are valid.

## Pin Mode Matching

**Pin Mode Matching** opens after **Add & Edit** when the imported symbol has an `unspecified` pin, or from the button below **Edit Pads/Pins**. Review the zoomable symbol preview, choose a component category and inspect clickable recommendations with explanations and source links. Exact datasheet profiles take precedence over category and name rules. Ambiguous pins retain `unspecified` until you choose a mode. Existing types and manual decisions are protected from automatic changes.

**Help** explains all twelve types. **Copy LLM Prompt** copies an English research prompt containing the exact component metadata and actual pin entries. **Reset** restores the types present when the dialog opened. **Save** writes exactly one selected type per pin occurrence, even if some pins remain unresolved. Closing the dialog discards its pending changes; the completed import remains saved. Metadata drafts in the Edit tab are preserved.
