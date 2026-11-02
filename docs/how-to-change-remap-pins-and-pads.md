# How to Change/Remap Pins and Pads

## Open the mapping dialog

1. Select the library, open **Edit**, search for the part and select it.
2. Check that its footprint reference points to an existing footprint in the selected library.
3. Click **Edit Pads/Pins**.

## Change numbers, names and mapping

In Edit, **Edit Pads/Pins** provides the editable columns **Pin Number | Pin Name | Pin Mode | Mapped Pad**, including all twelve KiCad electrical pin modes. Double-click pin numbers in the symbol preview or pads in the footprint preview to edit numbers. KiCad connects pins to pads by number, so matching a pad sets the symbol pin number. Renaming a mapped pad updates its linked pin. Number swaps are supported, and conflicting final numbers are rejected.

1. Select a row to highlight its pin and mapped pad in the previews.
   Enable **Show silkscreen (F.SilkS / B.SilkS)** below the footprint preview header to see the front and back outlines and text. The checkbox affects only the preview; pads remain editable by double-click.
2. Edit **Pin Number**, **Pin Name** or **Mapped Pad** in the table, and choose an electrical type in **Pin Mode**.
3. To rename a pad, double-click it in the footprint preview. To renumber a pin, double-click it in the symbol preview.
4. Review the final numbers and connections, then click **OK** to save. **Cancel** discards the dialog changes.

Changing a pin number rematches it to a pad with that number, or leaves it unmapped if no matching pad exists. Renaming a mapped pad also renumbers its linked pin. For number swaps, finish all changes before confirming so that the final numbers are valid.

## External footprint changes and KiCad upgrades

With Git enabled, the manager checks local changes during its background repository checks and before opening **Edit Pads/Pins**. When external footprint edits need a decision, **Review library changes** appears beside Pull and Push. The same action is available in the library's Git settings.

The review shows the diff against the last local commit, including added and deleted footprint files. **Commit changes** validates the library and records the displayed changes in a separate local commit. **Revert changes** restores the last committed bytes and removes newly added footprints listed in the review. **Decide later** preserves external changes and leaves automatic writing paused. Reverting does not create a new commit. Changes already pushed to a remote are unaffected.

**Visual review** is the default view. Select a file to compare **Before (last commit)** and **After (working copy)** at the same scale. Zoom and pan are synchronized; **Reset View** fits both versions together. Changed geometry is red in the old version and green in the new version. Footprint pads, drill holes, outlines and visible text are drawn directly from the captured review snapshots. For symbol-library files, select one symbol in the additional selector.

The table below the previews contains only changed properties and their old/new values, such as pad numbers, sizes, drill dimensions, positions or descriptions. Known formatting and generated metadata changes are omitted from this table. Added and removed files are labelled explicitly. **Full diff** retains the exact text comparison for unknown fields, unsupported geometry, 3D model changes and malformed files. Both previews use the same snapshots as the decision; they do not reread the active files while the review is open.

The manager detects newer KiCad file-format or generator versions. Known serialization-only upgrades are validated and committed automatically as `chore: Adopt KiCad format migration`, preserving KiCad's exact file bytes. Supported equivalences include legacy `module` headers, stroke syntax, reference/value properties, numeric formatting, generated UUIDs and removal of electrical numbers from non-plated holes. Geometry, electrical mapping, text values, and unknown schema changes require the review above. The manager adopts files saved by KiCad; it does not run KiCad to convert files or downgrade their format.

Before applying a reviewed decision, the manager checks the file contents, Git HEAD, and index again. A changed file requires a fresh review. Failed commits preserve external edits and restore the previous Git index through the normal recovery journal. Existing staged changes, renames, and changes outside the managed footprint files remain blocked for manual Git handling. Symbol files can participate in a detected KiCad format migration.

If reverting changes affects a loaded part, reload it before editing further. Unsaved metadata drafts remain protected. In automatic synchronization mode, accepted commits follow the configured push workflow; in manual mode, use **Push changes** when ready.

## Pin Mode Matching

**Pin Mode Matching** opens after **Add & Edit** when the imported symbol has an `unspecified` pin, or from the button below **Edit Pads/Pins**. Review the zoomable symbol preview, choose a component category and inspect clickable recommendations with explanations and source links. Exact datasheet profiles take precedence over category and name rules. Ambiguous pins retain `unspecified` until you choose a mode. Existing types and manual decisions are protected from automatic changes.

**Help** explains all twelve types. **Copy LLM Prompt** copies an English research prompt containing the exact component metadata and actual pin entries. **Reset** restores the types present when the dialog opened. **Save** writes exactly one selected type per pin occurrence, even if some pins remain unresolved. Closing the dialog discards its pending changes; the completed import remains saved. Metadata drafts in the Edit tab are preserved.
