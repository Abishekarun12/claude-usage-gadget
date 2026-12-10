# Claude Usage Gadget for Linux (Ubuntu / GNOME)

**Easiest:** one command, run as your normal user (not with sudo):

```bash
curl -fsSL https://raw.githubusercontent.com/Abishekarun12/claude-usage-gadget/main/get.sh | bash
```

**Or from this folder:**

1. Download [`claude-usage-gadget.zip`](claude-usage-gadget.zip) (click it, then the download button).
2. Optional: check it with `sha256sum -c SHA256SUMS` in the download folder.
3. Install:
   ```bash
   cd ~/Downloads && unzip -o claude-usage-gadget.zip && cd claude-usage-gadget && ./install.sh
   ```
4. Log out and back in once, so GNOME loads the top-bar button.

The gadget updates itself after that. Full guide: [docs/Claude-Usage-Gadget-Guide.pdf](../../docs/Claude-Usage-Gadget-Guide.pdf).
