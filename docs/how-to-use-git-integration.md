# How to Use the Git integration

Select a library in Settings and open **Library Git Settings** to enable Git, choose the remote and working branch, enter your author name/email, and select automatic or manual synchronization. Existing libraries keep Git disabled until you enable it. Git and Git LFS are installed separately; the dialog provides installation links, an executable path and a tools check. Libraries without Git remain usable.

## Download a library

**Download library via Git** accepts HTTPS and SSH repository URLs, including `git@host:team/library.git`. Choose a destination that does not already exist. Leave the branch blank to use the remote default. HTTPS uses your installed credential helper; SSH uses existing keys or an agent. Unknown SSH host fingerprints require explicit confirmation. Passwords, tokens and private keys are not stored in application settings.

## Local commits and synchronization

With Git enabled, completed imports, edits, removals and geometry changes create local commits, including offline and in manual synchronization mode. Enabling Git also adds hidden `ApiumPartId` properties in a separate commit. Native KiCad files remain the source of truth. Remote changes are prepared in a detached temporary worktree; the application does not create user branches or force-push.

The main toolbar provides **Pull updates** and **Push changes** for the selected library, immediately to the left of the library selector. Pull integrates remote changes without publishing yours. Push integrates first, then publishes. Push text turns green when there are unpublished local commits; Pull text stays gray. Tooltips show the number of local and remote commits, and the library selector also shows both counts. Manual synchronization reports its progress and result in the status bar.

**Remote check interval** in **Library Git Settings** sets the interval from 1 to 1440 minutes (default: five minutes). All enabled, unpaused libraries check remote updates while the app is open, including in manual mode. This background check fetches commit information without applying changes or publishing local commits. Failed checks keep the last known counts and add an explanation to the button tooltips. Automatic mode also synchronizes at this interval and after local GUI edits. Temporary network failures retry after one, five and fifteen minutes; other failures wait for a manual retry or a settings change.

When Git is disabled, the selector says **Git disabled**, both synchronization buttons are disabled, and edits do not create Git commits. Existing uncommitted changes must be reviewed and committed with an external Git tool before enabling Git in an existing repository. A disabled Push button's tooltip explains the blocking condition.

## Resolve conflicts

Conflicts show the previous value, your change and the remote authors. Independent property changes are combined automatically. Pin/pad/model geometry is checked as a group, with read-only symbol and footprint comparisons. Model conflicts identify the changed file and authors; an embedded 3D viewer is deferred. **Decide later** preserves the conflict operation and pauses writing to that library. **Abort synchronization** preserves your original local commits. Other libraries remain usable.

## Work with external Git tools

Unsaved part edits delay applying remote changes. External footprint edits make **Review library changes** appear beside Pull and Push. Inspect the diff, then choose **Commit changes**, **Revert changes**, or **Decide later**. Commits are validated and recorded separately; reverting restores the last local commit. Added and deleted footprints are included in the review. The same action is available in **Library Git Settings** and before opening **Edit Pads/Pins**.

The default **Visual review** tab compares the captured old and new graphics side by side, with synchronized zoom/pan and red/green change highlights. The compact table lists only changed values. Choose another file or symbol with the selectors. **Full diff** provides the complete text comparison when more detail is needed; unsupported 2D geometry and 3D models are flagged.

Known serialization-only upgrades saved by newer KiCad versions are validated and adopted automatically in a separate migration commit. Geometry, pin/pad mapping, text content, and unknown schema changes require review. The manager preserves the bytes saved by KiCad. See [external footprint changes and KiCad upgrades](how-to-change-remap-pins-and-pads.md#external-footprint-changes-and-kicad-upgrades) for details.

Pause synchronization before working in the console. Staged files, unsupported external changes, branch changes and running Git operations continue to block automatic writes. The checkout remains usable with normal Git tools. Submodules and symbolic links are not supported in managed Git libraries. The registered library must be the repository root.

## Recover interrupted operations

Library edits are prepared and validated before replacing active files. Recovery journals, backups and temporary integration worktrees live outside tracked assets under `ApiumLibraryManager/repositories` in the application settings area. After an interrupted operation, use **Recover interrupted operation** in the per-library settings. Recovery stops if files or the index changed externally. Do not delete Git lock files to bypass an active operation. `APIUM_MANAGER_STATE_ROOT` can override the state location for isolated tests or managed deployments.
