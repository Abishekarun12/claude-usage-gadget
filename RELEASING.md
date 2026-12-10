# Releasing a new version

Every installed gadget checks GitHub once a day. When you publish a newer release, users get a
notification with **Update now**, **What's new** and **Skip this version**, and the update installs
itself (downloaded, checked against its SHA-256 checksum, then `install.sh --update`).

## Steps

1. **Make your changes** and test them locally (`./install.sh`).
2. **Bump the version** in `claude_usage_gadget.py`:
   ```python
   VERSION = "2.1.0"
   ```
   Use [semantic versioning](https://semver.org/): `2.0.1` for fixes, `2.1.0` for new features,
   `3.0.0` for big or breaking changes.
3. **Describe the changes** at the top of `CHANGELOG.md`:
   ```markdown
   ## [2.1.0] - 2026-12-20
   ### Added
   - ...
   ### Fixed
   - ...
   ```
   This text becomes the release notes and the "What's new" in the update notification.
4. **Commit, tag and push**:
   ```bash
   git add -A
   git commit -m "Release v2.1.0"
   git tag v2.1.0
   git push origin main --tags
   ```
5. The **Release** workflow (GitHub → Actions) checks that the tag matches `VERSION`, builds
   `claude-usage-gadget.zip` (Linux) and, on a Windows runner, `ClaudeUsageGadget-Setup.exe` and
   `ClaudeUsageGadget-Portable.exe`, on an Apple Silicon runner `ClaudeUsageGadget-mac.dmg`, writes
   `SHA256SUMS` for all of them and publishes the release
   with your changelog notes. It then copies the same files into the repo, in
   `installers/linux/`, `installers/windows/` and `installers/mac/` (with a `SHA256SUMS` in each), and pushes that to
   `main`. It takes about 10 minutes.

   Every push of app code to `main` also rebuilds the installers in `installers/linux` and
   `installers/windows` (no release is made then; the in-app updater only follows releases).

   To try a Windows build without releasing: GitHub → Actions → Release → **Run workflow**. The
   exes are attached to that run as a downloadable artifact.
6. Within a day, every user's gadget offers the update. Anyone can update immediately with
   *Check for updates…* in the menu or `claude-usage-gadget --update`.

## Notes

- If the tag and `VERSION` don't match, the workflow stops without publishing anything.
- If you change the GNOME extension (`gnome-extension/`), users get a "log out and back in once"
  note after updating. The installer detects that automatically.
- Don't delete or replace the assets of a published release. Publish a new version instead.
