# How to Use the Git integration

Select a library in Settings and open **Library Git Settings** to enable Git, choose the remote and working branch, enter your author name/email, and select automatic or manual synchronization. Existing libraries keep Git disabled until you enable it. Git and Git LFS are installed separately; the dialog provides installation links, an executable path and a tools check. Libraries without Git remain usable.

## Download a library

**Download library via Git** accepts HTTPS and SSH repository URLs, including `git@host:team/library.git`. Choose a destination that does not already exist. Leave the branch blank to use the remote default. HTTPS uses your installed credential helper; SSH uses existing keys or an agent. Unknown SSH host fingerprints require explicit confirmation. Passwords, tokens and private keys are not stored in application settings.

## Local commits and synchronization

With Git enabled, completed imports, edits, removals and geometry changes create local commits, including offline and in manual synchronization mode. Enabling Git also adds hidden `ApiumPartId` properties in a separate commit. Native KiCad files remain the source of truth. Remote changes are prepared in a detached temporary worktree; the application does not create user branches or force-push.

The main toolbar provides **Pull updates** and **Push changes** for the selected library. Pull integrates remote changes without publishing yours. Push integrates first, then publishes. Automatic mode synchronizes all enabled, unpaused libraries while the app is open, after local GUI edits and every five minutes. Temporary network failures retry after one, five and fifteen minutes; other failures wait for a manual retry or a settings change.

## Resolve conflicts

Conflicts show the previous value, your change and the remote authors. Independent property changes are combined automatically. Pin/pad/model geometry is checked as a group, with read-only symbol and footprint comparisons. Model conflicts identify the changed file and authors; an embedded 3D viewer is deferred. **Decide later** preserves the conflict operation and pauses writing to that library. **Abort synchronization** preserves your original local commits. Other libraries remain usable.

## Work with external Git tools

Unsaved part edits delay applying remote changes. Pause synchronization before working in the console; external staged or modified files, branch changes and running Git operations block automatic writes. The checkout remains usable with normal Git tools. Submodules and symbolic links are not supported in managed Git libraries. The registered library must be the repository root.

## Recover interrupted operations

Library edits are prepared and validated before replacing active files. Recovery journals, backups and temporary integration worktrees live outside tracked assets under `ApiumLibraryManager/repositories` in the application settings area. After an interrupted operation, use **Recover interrupted operation** in the per-library settings. Recovery stops if files or the index changed externally. Do not delete Git lock files to bypass an active operation. `APIUM_MANAGER_STATE_ROOT` can override the state location for isolated tests or managed deployments.
