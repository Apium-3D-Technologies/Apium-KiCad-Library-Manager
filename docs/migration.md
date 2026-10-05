# Manager repository migration

Source monorepo HEAD: `949dd4273794648711f0faca685160b7cce89858`.

The manager history reconstructs 50 source commits affecting `scripts/` or `tests/`, in their original order. Author identities and original author timestamps are retained. Commit IDs and committer timestamps are new. Each reconstructed commit records its full source commit ID and original subject. `migration-map.json` maps old commits to new commits.

The original source snapshots were replayed before adding standalone conversion, multi-library settings and packaging. Historical snapshots can refer to the original converter and monorepo paths; the current application is independent of those. The initialized target's icons and setup/build placeholders were retained during reconstruction.

The original monorepo remains an unchanged reference. The new repositories are nested inside it because these are the target directories supplied for migration. They can be relocated as sibling checkouts after migration; settings accept arbitrary library folders. No remote repository was created or pushed.
