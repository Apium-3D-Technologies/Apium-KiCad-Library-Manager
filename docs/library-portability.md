# Portable library data

For the conventional library layout, register the library's root folder in the Manager's Settings on the new computer. The library does not depend on the old computer's Manager settings, original import paths, image conversion cache or installed fonts to edit existing parts or add variants to saved logo families.

```text
library/
  symbols/Apium.kicad_sym
  footprints/Apium.pretty/*.kicad_mod
  3dmodels/*.step
  assets/logos/presets.json
  assets/logos/<family-id>/logo.json
  assets/logos/<family-id>/source.<format>
  assets/logos/<family-id>/geometry.json
  assets/logos/<family-id>/preview.png
  assets/logos/<family-id>/variants/<variant-id>.json
  .gitignore
  .gitattributes
```

The single symbol file and `.pretty` directory can also sit directly in the root. Automatic discovery requires exactly one of each. It derives the KiCad model variable from the symbol filename: `Apium.kicad_sym` gives `APIUM_LIB`. This convention makes a standard library discoverable from its files. A library using manually customized paths or another model-variable name must retain those custom registration settings; automatic discovery does not infer arbitrary layouts.

## Where editing data lives

| Data | Portable location |
| --- | --- |
| Component properties, search terms and stable part IDs | `.kicad_sym` properties |
| Symbol pins, names, electrical types and geometry | `.kicad_sym` symbol definitions |
| Footprint pads, graphics, models and transforms | `.kicad_mod` files |
| Referenced 3D model data | `3dmodels/`, referenced through the library's KiCad path variable |
| Original logo, family name, search terms, checksums and conversion recipe | `assets/logos/<family-id>/source.*` and `logo.json` |
| Normalized contours, including holes | `assets/logos/<family-id>/geometry.json` |
| Saved conversion preview | `assets/logos/<family-id>/preview.png` |
| Size, side, material, footprint ownership and generated hash per variant | `assets/logos/<family-id>/variants/*.json` |
| Shared size presets | `assets/logos/presets.json` |

Logo metadata contains relative filenames, rather than the absolute path to the original artwork. New variants use the stored contours. The import file can therefore be removed from its original location after a successful save. The original source is preserved inside the family folder as well.

Generated logo **footprints stay in the flat `.pretty` directory**, so KiCad can discover them normally. Artwork sources and management metadata belong under `assets/logos/`; moving the footprint files into that assets tree would break their KiCad library references.

Older logo footprints created outside the logo tool remain valid PCB artwork. They do not automatically have a family, original source or reproducible conversion recipe. Import an original image through the logo tool to create a managed family; the Manager does not invent missing source history or silently replace legacy footprints.

## Git and moving computers

An allowlist-style `.gitignore` must allow every parent directory as well as the family files. The Manager appends these scoped rules during logo writes and preset saves, preserving other existing rules:

```gitignore
!/assets/
!/assets/logos/
!/assets/logos/**
!/.gitattributes
```

The matching attributes preserve exact source bytes and generated footprint hashes across different Git line-ending settings. Original images may still use Git LFS if the library's `.gitattributes` requests it.

Before transferring a library, finish any pending Manager operation and commit the complete library data. Clone it normally, hydrate Git LFS objects (`git lfs pull` when applicable), and register the new root folder. On case-sensitive filesystems, model and footprint filenames must exactly match their references. KiCad itself also needs its path variable set to the new root, such as `APIUM_LIB`; that installation-specific location is not embedded into the library data.

User interface preferences, registered absolute root paths, Git author/authentication settings and API credentials remain local to each user. Temporary operation locks, recovery backups and synchronization worktrees are local operational state, rather than the source of component or logo editing data. They are not copied into library assets or shared through Git.
