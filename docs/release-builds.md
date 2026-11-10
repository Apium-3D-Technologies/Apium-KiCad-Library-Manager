# Native binary releases

The [GitHub Actions workflow](../.github/workflows/release.yml) builds four native binaries when **any tag is pushed to GitHub**. A branch push does not publish a release.

| Target | Native runner | Release download |
| --- | --- | --- |
| Windows AMD64 | `windows-2022` | `Apium_KiCad_Library_Manager_win_amd64.zip` |
| macOS AMD64 / Intel | `macos-15-intel` | `Apium_KiCad_Library_Manager_mac_amd64.tar.gz` |
| macOS ARM64 / Apple Silicon | `macos-15` | `Apium_KiCad_Library_Manager_mac_arm64.tar.gz` |
| Ubuntu AMD64 | `ubuntu-22.04` | `Apium_KiCad_Library_Manager_linux_amd64.tar.gz` |

Linux ARM64 and Windows ARM64 are excluded from releases. Ubuntu's native PyQt5 and Qt SVG packages are installed into a system-site-packages virtual environment using Ubuntu's Python; Windows and macOS use Python 3.12 and the upstream wheels. The Linux build also installs `python3-cairo` to satisfy the `pycairo` dependency of the runner's system PyGObject package, which is visible to `pip check` in this environment. The runner architectures are documented in [GitHub's runner reference](https://docs.github.com/en/actions/reference/runners/github-hosted-runners). Ubuntu provides [Qt SVG bindings](https://packages.ubuntu.com/jammy/python3-pyqt5.qtsvg) and [Python Cairo bindings](https://packages.ubuntu.com/jammy/python3-cairo) for the Linux build.

Each archive contains the executable, `LICENSE`, and `BUILD.json` identifying the target, Git commit, tag and Python version. Unix archives preserve executable permissions. Python, Qt and application resources are embedded by the existing PyInstaller build; installed Python is not required to run a download. macOS output remains a standalone executable, rather than an `.app` or DMG. Git and optional Git LFS remain external tools.

## Publish a version

1. Commit the workflow and its supporting files, then push them to the GitHub repository.
2. Tag the desired commit and push the tag to a remote that reaches GitHub, for example:

   ```bash
   git tag -a v0.2.0 -m "Release v0.2.0"
   git push origin v0.2.0
   ```

3. Watch **Actions → Build and release binaries**. After every target succeeds, the workflow publishes the release for that tag automatically.

The tagged commit must contain the workflow. Merely adding the workflow later does not rebuild existing tags. If a repository mirrors to both GitHub and GitLab, the tag must reach GitHub to trigger GitHub Actions.

All tag names trigger builds. Semantic-version tags containing a prerelease suffix, such as `v0.2.0-rc.1` or `0.2.0-beta.1`, become GitHub prereleases and are not marked Latest. Other tags become regular releases. The tag identifies the release; the static Python package version in `pyproject.toml` is not rewritten during the build.

## Checks, uploads and retries

- Every build runs packaging tests, imports the GUI dependencies, and uses the existing `src/build.py` native build.
- The package step checks both the interpreter architecture and the PE, Mach-O or ELF executable header. It then starts the actual bundled GUI in offscreen mode with isolated, empty settings, and requires a successful exit.
- Each runner uploads its archive and checksum. The release job requires the complete four-target set and verifies every checksum before creating `SHA256SUMS`.
- Publication uses a draft until all five download assets (four archives plus `SHA256SUMS`) have uploaded. Failed builds produce no release; an interrupted upload leaves an unpublished draft. Rerunning failed jobs can finish that draft.
- A release that is already published is left unchanged on reruns. Publish changed binaries under a new tag.

Only the release job receives `contents: write`; build jobs have read access. The workflow uses the repository's automatic `GITHUB_TOKEN`, with no additional personal access token required. Actions must be enabled, and organization/repository policies must permit this workflow and its release permissions. Referenced GitHub actions are pinned to commit SHAs.

## Validate without publishing

Once the workflow is on the default branch, choose **Run workflow** on a branch in the GitHub Actions UI, or run:

```bash
gh workflow run release.yml --ref main
```

A manual branch run builds and uploads all four target artifacts but skips the release job. A run explicitly targeting a tag can publish its release. Build artifacts are retained for 14 days; published release downloads remain attached to their release.

Local checks for the platform-independent packaging logic:

```bash
python -m unittest discover -s src/tests -p test_build_output.py -v
python -m unittest discover -s src/tests -p test_release_artifacts.py -v
```

After a native build, `python src/release_artifacts.py package --target win_amd64` (or another target from the table) verifies and packages that host's executable into `release/`. Generated archives, checksums and build files are ignored by Git.

These builds are not code-signed or notarized. Windows/macOS may apply their usual checks for downloaded applications. Linux binaries use Ubuntu 22.04 as their build baseline and still require the normal desktop/graphics system libraries; they are not cross-distribution AppImages.
