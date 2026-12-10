# Claude Usage Gadget for Mac (Apple Silicon: M1 and newer)

| File | What it is |
|---|---|
| [`ClaudeUsageGadget-mac.dmg`](ClaudeUsageGadget-mac.dmg) | The app. Open it and drag **Claude Usage Gadget** onto **Applications**. |

1. Click the file above, then the download button.
2. Open the DMG and drag the app into **Applications**.
3. Open it from Applications. The app isn't signed by Apple yet, so macOS says it can't check it:
   click **Done**, open **System Settings → Privacy & Security**, scroll down and click **Open Anyway**,
   then confirm. You only do this once.
4. The gauge ring appears in the **menu bar**. Click it to show the meter; right-click (or Control-click)
   for every option.

The first time you switch modes or continue a chat, macOS asks whether the app may control
**System Events** (for the wallpaper) and **Terminal**: click **OK**.

To check a download: `shasum -a 256 ClaudeUsageGadget-mac.dmg` and compare with `SHA256SUMS`.

The app updates itself after that. Full guide: section 14 of [docs/Claude-Usage-Gadget-Guide.pdf](../../docs/Claude-Usage-Gadget-Guide.pdf).

> The DMG is built on GitHub's Apple Silicon Macs by the build workflow and placed here automatically.
