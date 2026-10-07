# Pin mode matching

The dialog is available after Add & Edit for imported symbols with unspecified electrical types, and manually from Edit. Normal Add and import CLI behavior is unchanged. Matching is local and requires no network connection. The copy-prompt action prepares an English research request; it does not call a model.

Each actual pin entry has a structural identity including its unit/body block. Duplicate numbers and alternate representations are separate rows. Only the selected dropdown value is saved. Recommendations, explanations and manual-choice markers stay in memory. Reset restores the opening snapshot; closing without Save discards dialog edits.

Auto Match can replace earlier automatic suggestions only for pins originally unspecified. Any explicit dropdown choice or recommendation click protects that row, including a deliberate unspecified choice. Existing defined pins are never automatically changed; a differing recommendation remains visible. Ambiguous alternatives require a user choice. Saving with unresolved pins is allowed.

The preview supports mouse-wheel zoom, dragging and Fit. Unit/body selection controls the displayed representation, and selecting a table row highlights its pin. Help distinguishes all twelve electrical types, including the difference between the no_connect electrical type and an unused-pin flag in a schematic.

## Rules and evidence

`pin_mode_profiles.py` contains curated source-linked profiles. Profiles require the exact full MPN, a recognized manufacturer, compatible package, complete pin-number set and matching names. A known profile with inconsistent metadata or pinout is rejected with a visible warning. Pin-name normalization handles inversion markers and separators without discarding polarity or arbitrarily splitting multifunction names.

`pin_mode_matching.py` applies profiles first, followed by component-category and limited name rules. Supply families and explicit voltage labels are recognized in active-device context. A connector contact remains passive, including GND/VBUS. Bare integer labels are not voltage labels. Generic serial, reference, bootstrap, exposed-pad and reserved pins are not guessed. Generic NC offers free and no_connect with their respective prerequisites; DNC explicitly expresses a forbidden connection. DU and reserved names require individual evidence.

Profiles cover the researched STM32, isolator, EEPROM, CAN, logic/buffer, MOSFET-driver, MAX318xx, regulator and power-switch variants in the example library. Common output leads use one representative driver where documented. Hidden power inputs require explicit confirmation because KiCad gives them global-net behavior. Stacked supply leads keep a representative power type; the other coincident leads are passive.

To extend a profile, add exact manufacturer/MPN/package evidence, account for every pin including unresolved leads, include a source URL and explain exceptions or configuration-dependent choices. Add a regression fixture independent of the profile's mapping. A higher automatic coverage rate is not grounds for an unsupported assignment.

## Saving and conflicts

`pin_modes.py` parses a snapshot losslessly. `update_symbol_pin_modes` uses the captured library's transaction and write lock, checks the opening file hash, validates the staged assets and replaces only electrical-type atoms. It does not require a footprint or normalize part IDs. A conflict or transaction failure leaves the dialog choices available and the library unchanged. Reload the part to reconcile a changed library. Inherited pins without a local definition are not edited in their base symbol.

## Read-only audit

Run the same matcher over a library without changing it:

```powershell
.venv/Scripts/python.exe -m apium_lib.pin_mode_audit path/to/Library.kicad_sym --output build/pin-mode-audit.md
```

The report separates automatic suggestions for originally unspecified pins, unresolved cases, existing-type differences and rejected profiles. Counts include repeated representations. It checks that the source hash is unchanged throughout the audit. Bulk repair, Connector/Other Passive category buttons and online automated research remain separate future work.

## Validation

```powershell
.venv/Scripts/python.exe -m unittest discover -s src/tests -v
```

Regressions cover real pinouts, alias boundaries, ambiguity, manual protection, all four GUI languages, prompts, exact import selection, preserved metadata drafts, unit/body selection, lossless edits and transaction failures. The KiCad ERC tests run when `kicad-cli` is available (or `KICAD_CLI` names its executable), otherwise they are explicitly skipped.
