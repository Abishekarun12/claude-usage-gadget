# Claude Usage Gadget for Windows 10 / 11

| File | What it is |
|---|---|
| [`ClaudeUsageGadget-Setup.exe`](ClaudeUsageGadget-Setup.exe) (recommended) | Installs for your user only, no administrator rights. Start-menu entry, starts with Windows (optional). |
| [`ClaudeUsageGadget-Portable.exe`](ClaudeUsageGadget-Portable.exe) | One file that runs from anywhere. Nothing is installed. |

1. Click a file above, then the download button.
2. Run it. The app isn't code-signed yet, so Windows may say *"Windows protected your PC"*: click **More info → Run anyway**.
3. The gauge ring appears in the taskbar corner (click **^** if it's hidden). Left-click it to show the meter, right-click for every option.

To check a download, compare this PowerShell output with `SHA256SUMS`:

```powershell
Get-FileHash .\ClaudeUsageGadget-Setup.exe
```

The app updates itself after that. Full guide: section 13 of [docs/Claude-Usage-Gadget-Guide.pdf](../../docs/Claude-Usage-Gadget-Guide.pdf).

> The `.exe` files are built on GitHub's Windows machines by the release workflow and placed here automatically.
