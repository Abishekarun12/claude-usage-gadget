<div align="center">

# Claude Usage Gadget

**A live fuel-gauge for your Claude plan limits, right on your desktop: Linux, Windows and Mac.**

[![Latest release](https://img.shields.io/github/v/release/Abishekarun12/claude-usage-gadget?label=release&color=e8732e)](https://github.com/Abishekarun12/claude-usage-gadget/releases/latest)
[![License: MIT](https://img.shields.io/badge/license-MIT-3c8f5a)](LICENSE)
![Platform](https://img.shields.io/badge/platform-Ubuntu%20%2F%20GNOME%20%7C%20Windows%2010%2F11%20%7C%20macOS%20(Apple%20Silicon)-4a3b30)

<img src="docs/images/meter-full.png" width="62%" alt="Full meter: gauge, pump, tank with smoking chimney"> &nbsp; <img src="docs/images/meter-compact-dark.png" width="28%" alt="Compact see-through meter, dark mode">

Developed by **[Abishek Arunachalam](https://abishek-portfolio.vercel.app)** · Full-Stack Developer • Laravel | AWS | Next.js

</div>

---

- **Live meter**: 5-hour session gauge, plus weekly and Opus/Sonnet read-outs with reset countdowns.
- **Alerts** at 50 / 75 / 90 / 100 % (your choice), and when a limit resets.
- **Top-bar button**: click to show or hide the meter; right-click for every option.
- **Personal ⇄ Office**: one toggle switches Claude Code (terminal and VS Code), the wallpaper, the accent colour and the badge between your own and your company account.
- **Answer Claude from a popup** *(new in 2.1)*: approve, always allow or reject what Claude Code wants to do, answer its questions, or open the project in VS Code to review first.
- **Status light** *(new in 2.1)*: see at a glance whether Claude is working, needs you, has finished or is stuck.
- **Stays logged in**: renews Claude Code's short-lived login for you.
- **Light and dark mode**, following Ubuntu's style.
- **Updates itself** from GitHub Releases.

⬇️ **Downloads, one folder per OS:** [`installers/linux`](installers/linux) · [`installers/windows`](installers/windows) · [`installers/mac`](installers/mac)

📘 **Full illustrated guide (PDF):** [docs/Claude-Usage-Gadget-Guide.pdf](docs/Claude-Usage-Gadget-Guide.pdf)

## Install on Linux

**One command** (Ubuntu / GNOME; run as your normal user, not with sudo):

```bash
curl -fsSL https://raw.githubusercontent.com/Abishekarun12/claude-usage-gadget/main/get.sh | bash
```

It downloads the latest release, checks its SHA-256 checksum and runs the installer, which asks for your password only to install system packages. Then **log out and back in once** so GNOME loads the top-bar button.

<details>
<summary>Or install manually from a release zip</summary>

1. Download `claude-usage-gadget.zip` from [`installers/linux`](installers/linux) or the [latest release](https://github.com/Abishekarun12/claude-usage-gadget/releases/latest).
2. Run:
   ```bash
   cd ~/Downloads && unzip -o claude-usage-gadget.zip && cd claude-usage-gadget && ./install.sh
   ```
3. Log out and back in once.
</details>

## Install on Windows

Windows 10 or 11 (64-bit). From [`installers/windows`](installers/windows) (or the [latest release](https://github.com/Abishekarun12/claude-usage-gadget/releases/latest)) download one of:

| File | What it is |
|---|---|
| **`ClaudeUsageGadget-Setup.exe`** (recommended) | Installs for your user only, no administrator rights. Adds a Start-menu entry and starts with Windows (you can untick that). |
| `ClaudeUsageGadget-Portable.exe` | One file that runs from anywhere (a USB stick, Downloads). Nothing is installed. |

The app isn't code-signed yet, so Windows SmartScreen may say *"Windows protected your PC"*. Click **More info → Run anyway**. You can check the download against `SHA256SUMS` in the release: `Get-FileHash .\ClaudeUsageGadget-Setup.exe` in PowerShell.

**Using it on Windows**

- The gauge ring appears in the taskbar corner. If you don't see it, click the **^** arrow and drag it onto the taskbar.
- **Left-click**: show or hide the meter. **Right-click**: every option. **Middle-click**: refresh.
- The meter works as on Linux: drag it anywhere, flip the Personal/Office toggle on it, double-click for details, right-click for the menu.
- **Personal ⇄ Office** switches Claude Code (terminal and VS Code) and the **wallpaper**. Name, icon, badge colour, wallpaper and browser are set per mode under *Personal / Office settings…*. (The accent colour is a GNOME feature and isn't changed on Windows.)
- **Continue a Claude Code chat** opens the chat in Windows Terminal (or Command Prompt) with `claude --resume`.
- Notifications appear as Windows notifications; click one to do what it offers (continue the chat, restart VS Code's Claude, update).
- Updates: the app checks GitHub daily. *Update now* downloads the new version, checks its SHA-256, and either runs the new setup silently or swaps the portable exe. The app restarts by itself.
- Settings live in `%APPDATA%\ClaudeUsageGadget\config.json`; saved logins and state in `%LOCALAPPDATA%\ClaudeUsageGadget`. The same command-line options work, e.g. `ClaudeUsageGadget.exe --mode office`.
- Uninstall from **Settings → Apps → Claude Usage Gadget**. It asks whether to remove your settings and saved logins too.

Build it yourself (scripts in [`packaging/windows`](packaging/windows)): `powershell -ExecutionPolicy Bypass -File packaging\windows\build.ps1` (needs Python 3.12 and, for the installer, Inno Setup 6).

## Install on Mac

macOS 12 or newer on Apple Silicon (M1, M2, M3, M4). Download **`ClaudeUsageGadget-mac.dmg`** from [`installers/mac`](installers/mac) (or the [latest release](https://github.com/Abishekarun12/claude-usage-gadget/releases/latest)), open it and drag **Claude Usage Gadget** onto **Applications**.

The app isn't signed by Apple yet. The first time you open it macOS says it can't check it: click **Done**, then **System Settings → Privacy & Security → Open Anyway**. You only do this once.

**Using it on Mac**

- The gauge ring is in the **menu bar** (no Dock icon). **Click**: show or hide the meter. **Right-click / Control-click**: every option.
- **Personal ⇄ Office** switches Claude Code in Terminal and VS Code, and the **wallpaper**. On a Mac, Claude Code keeps its login in the **Keychain**; the gadget saves and restores it there. The first switch asks to let the app control *System Events* (wallpaper): click **OK**.
- **Continue a Claude Code chat** opens the chat in Terminal with `claude --resume` (macOS asks once to let the app control Terminal).
- Notifications come from macOS. When one offers an action (continue the chat, restart VS Code's Claude, update), it's also at the top of the menu-bar menu.
- **Start at login** is in the menu. Updates download, verify and replace the app in Applications, then restart it.
- Settings: `~/Library/Application Support/ClaudeUsageGadget/config.json`.

Build it yourself on an Apple Silicon Mac: `bash packaging/mac/build.sh`.

## Updates

The gadget checks GitHub **once a day**. When a new version is out, a notification offers:

- **Update now**: downloads the release, verifies its SHA-256 checksum and installs it. The gadget restarts by itself, without a password prompt.
- **What's new**: opens the release notes.
- **Skip this version.**

You can also check any time with **Check for updates…** in the right-click menu or the About window, or in a terminal:

```bash
claude-usage-gadget --check-update   # just check
claude-usage-gadget --update         # download and install now
```

Your settings and saved accounts are kept. Set `"check_updates": false` in the settings to turn the daily check off. (Maintainers: see [RELEASING.md](RELEASING.md).)

<p align="center"><img src="docs/images/actions-bar.png" width="95%" alt="Actions bar"></p>

## Top-bar button

On GNOME, the installer adds a small top-bar extension:

- **Left-click** the `7d 7%` button to **show or hide the meter**. It appears in front of all apps, at the exact spot where you placed it, and stays on top until you click the button again.
- **Right-click** it to open the **actions bar**: a row of icon buttons (hover over one to see its name).
- **Middle-click** it to refresh.
- The meter is hidden when you log in and only appears when you click. Set `"show_at_login": true` in the `widget` settings to have it on screen from the start.

| Icon | Action |
|---|---|
| ↻ | Refresh now |
| 🏠 ◯━ 🏢 | Personal ⇄ Office toggle switch |
| 👥 | Personal / Office settings |
| 💬 | Continue a Claude Code chat with the current account |
| ☰ | Details window |
| 🌐 | Open the claude.ai usage page |
| 🖥 | Show or hide the meter |
| ⤒ | Bring the meter to the front |
| 🔑 | Set the claude.ai cookie |
| ◐ | Theme: System → Light → Dark |
| ⚙ | Edit settings |
| 🔔 | Send a test notification |
| ⓘ | About (version, developer, check for updates) |
| ⏻ | Quit |

The actions bar closes when you right-click the button again, click outside it, or press Esc.

> After installing, **log out and back in once**, because GNOME only loads extensions at login. Until then you'll see the old text menu: its first item, **Show meter / Hide meter**, does the same job, and middle-clicking the icon toggles the meter too. If the menu's first line starts with ⚠, it tells you why the extension isn't active.

## Personal / Office mode

Use your own Claude subscription and your company's Claude account side by side, and switch with one click. The switch changes the login used by **Claude Code in the terminal and the VS Code extension**, and the gadget's numbers and alerts follow the active account.

**One-time setup** (actions bar → people icon, or the meter's right-click menu → *Mode* → *Set up accounts…*):
1. With Claude Code logged in to your personal account, press **Save current login here** next to *Personal*.
2. Press **Log in with another account…**. A terminal opens running `claude`: type `/login` and sign in with your company email, then press **Save current login here** next to *Office*.
3. Optionally pick a **browser profile** for each mode, so the gadget's claude.ai links open in the browser profile that's logged in to that account. (An app can't switch the account a browser is logged into, so use one Chrome or Brave profile per account.)

**Switching: flip the toggle** 🏠 [ ◯━ ] 🏢
- in the **actions bar** (right-click the top-bar icon)
- **on the meter**, under the gauge (click it)
- in the meter's right-click menu: **Office mode** check item (on = Office, off = Personal)
- or in a terminal: `claude-usage-gadget --mode office`, `--mode personal`, or `--mode` to see the current mode

Flipping it changes everything together: the Claude Code login (terminal and VS Code), the **Claude model** you picked for that account, the **wallpaper**, the **accent colour**, the meter's badge and the top-bar icon. 

**VS Code:** a Claude chat that's already open in VS Code keeps the account it started with, and it can even write that login back over your switch. So when you flip the toggle while VS Code has Claude chats open, you get a notification with a **Restart VS Code's Claude** button. The restarted chat then uses the new account. If an open chat writes the old login back, the gadget warns you and offers **Restart & switch again**. Reloading VS Code also works: Ctrl+Shift+P → *Developer: Reload Window*. Set `"vscode_on_switch"` to `"restart"` to always restart without asking, or `"ignore"` to turn this off.

**Continue a chat on the other account:** Claude Code saves chats on your computer, not inside the account, so a chat started on Personal can carry on under Office (or the other way round).
- After you flip the toggle, a notification offers to **continue your most recent chat** with the new account.
- Or open **Continue a chat** (chat icon in the actions bar, or the right-click menu). It lists your recent Claude Code chats with **Continue** (picks the chat up as it is) or **Continue as a copy** (forks it, leaving the original untouched). The chat opens in a terminal in its own project folder: `claude --resume <id>`.
- In VS Code, restart its Claude after switching, then open the chat from Claude's past conversations.
- Chats on the claude.ai website stay with the account they were made on.
- Continuing sends the whole conversation to the active account, so think twice before moving private chats to a company account.

**Choose the Claude model per account:** each column in *Personal / Office settings* has a **Claude model** list. For example, use Opus on your company account and Sonnet on your personal one, so switching mode switches the model as well.

| Choice | What Claude Code uses |
|---|---|
| Don't change | whatever it's set to now (the default) |
| Account default | Claude Code's own default for that account's plan |
| Opus · Sonnet · Haiku · Fable | that model (Fable depends on your plan) |
| Opus plan + Sonnet | Opus while planning, Sonnet while making changes (`opusplan`) |
| Other model name… | any name Claude Code accepts, e.g. `claude-opus-5-5` or `opus[1m]` |

To change the model right away, use the ✦ **model** button in the actions bar, **Model** in the meter's right-click menu, or `claude-usage-gadget --model sonnet` (`--model` alone shows the current model and each mode's choice). That also becomes the active mode's model.

The gadget writes the `model` field of Claude Code's `~/.claude/settings.json`, the same as `/model` does, and keeps every other setting. New chats in the terminal and VS Code use it. A chat that's already open keeps its model until you start a new one or type `/model`. Starting `claude --model …` or setting `ANTHROPIC_MODEL` still overrides it for that session.

**Log out of an account:** each column in *Personal / Office settings* has a **Log out** button (or run `claude-usage-gadget --logout office` in a terminal). It removes that account's saved login and claude.ai cookie from this computer. If it's the account Claude Code is using right now, Claude Code in the terminal and VS Code are logged out too, using Claude Code's own `claude auth logout`. The mode's name, wallpaper and other look settings are kept, so you can log in again later.

**Customise each mode** (actions bar → people icon, or right-click menu → *Personal / Office settings…*). Changes are saved immediately:

| Setting | |
|---|---|
| Name / icon | e.g. rename *Office* to your company name, pick any emoji |
| Badge colour | colour of the meter badge and the toggle |
| Wallpaper | any image, or ✕ to leave the wallpaper alone in that mode |
| Accent colour | Ubuntu's accent colour (Yaru variants on Ubuntu 24.04; GNOME 47+ accent colours) |
| Browser | browser profile for the gadget's claude.ai links |
| Claude model | the model Claude Code uses in that mode (see above) |
| *Use my current desktop look* | saves the wallpaper and accent colour you have right now for that mode |

When you first save your Personal login, your current wallpaper and accent are remembered as the Personal look, so switching back restores your desktop.

**How it works:** Claude Code keeps its login in `~/.claude/.credentials.json` (the `claudeAiOauth` key) and `~/.claude.json` (the `oauthAccount` key). Switching swaps only those two keys, so your projects, settings and MCP servers stay as they are. Before switching away from an account, its latest tokens are saved first, because Claude Code refreshes them. If you're logged in to an account that hasn't been saved, it's backed up before the switch. Saved logins are kept in `~/.local/share/claude-usage-gadget/accounts/`, readable only by you. Each mode can also have its own claude.ai cookie: *Set claude.ai cookie…* saves it for the active mode.

## Answer Claude from a popup (new in 2.1)

<p align="center"><img src="docs/images/approval-popup.png" width="560" alt="Approval popup"></p>

When Claude Code needs your OK (in the terminal, in VS Code or in the desktop app), a popup shows what it wants to do: the command, or the file change as **Before / After**.

| Button | What it does |
|---|---|
| **Approve** | lets Claude do it this once |
| **Always allow** | approves, and tells Claude Code not to ask again for the rule shown (only when Claude Code offers one) |
| **Reject** | says no; type a note first to tell Claude why or what to do instead |
| **Open in VS Code** | opens the project (and the file to be changed) so you can review it first |
| **Answer in Claude Code** | closes the popup and leaves the question to the terminal / VS Code |

When Claude asks you a **question** with choices, you get the same kind of popup: pick an answer (or several, or type your own) and press **Send**.

<p align="center"><img src="docs/images/question-popup.png" width="460" alt="Question popup"></p>

**Status light.** The top-bar / tray icon gets a coloured dot and the meter shows a chip with what Claude is doing:

<p align="center"><img src="docs/images/claude-status.png" width="720" alt="Working, needs you, finished, stuck"></p>

- 🔵 **Working**, 🟠 **Needs you** (a popup or a prompt is waiting), 🟢 **Finished**, 🔴 **Stuck**: stopped by an error (rate limit, login, server), no progress for 5 minutes, or waiting for you for 5 minutes.
- Several sessions at once? The most urgent one is shown. Click the chip (or *Claude:* in the menu) to see every session; click one to open it in VS Code.
- A notification tells you when a longer task finishes or Claude gets stuck.

**Turning it on.** After updating, the gadget asks once. It adds hooks to Claude Code's `~/.claude/settings.json` (your own settings and hooks stay as they are) and starts with your next Claude Code session. If you don't answer a popup within a minute, Claude Code asks you as usual, so you never block Claude by being away. Turn it off from the menu (*Claude: … → Popups for Claude's questions and approvals*) or with `claude-usage-gadget --claude-live off`. Settings (`claude_live` in the settings file): `timeout` (seconds a popup waits, default 60), `stuck_minutes` (default 5), `popups` (false = status only), `notify_finished`.

The popups only talk to Claude Code on this computer (a local connection with a secret key). Before deleting the portable Windows exe or the Mac app by hand, turn this off first so Claude Code doesn't keep looking for it; the Windows and Linux uninstallers do that for you.

## Light and dark mode

The default is **System**: the meter, desktop gadget and panel follow Ubuntu's *Settings → Appearance → Style* (Light/Dark), and switch the moment you change it. To force a theme:
- the **◐** button in the usage panel cycles *System → Light → Dark*. Its tooltip shows the current choice.
- **Theme** in the gadget's right-click menu, or in the tray menu
- or set `"theme": "system" | "light" | "dark"` in the settings file

On other desktops (KDE, etc.), System mode uses the freedesktop appearance setting.

## The desktop gadget

An illustrated widget sits on your desktop behind your windows, visible on every workspace:

| Part | Shows |
|---|---|
| **Fuel gauge** | your **5-hour session** limit. The needle starts at **F** and falls toward **E** as you use it. |
| **Tank** | your **weekly** limit. The liquid drops as you use it. |
| **Smoke chimney** | how hard you're running. Thin grey wisps at low usage; thick, dark, fast smoke with embers at 90% and above. |
| **Pipes and labels** | exact percentages: 5-hour, Weekly and Opus (or Sonnet). Liquid flows faster through a pipe as its usage rises. |

- By default the gadget is **compact and see-through**: just the gauge and the three read-out lines float on your wallpaper. Clicks on the empty parts go through to the desktop.
- **Drag** it where you want, then turn on **right-click → Lock position** to keep it fixed there. **Double-click** opens the details window.
- Right-click menu: *Gadget size*, *Lock position*, *Show tank & chimney* (the full illustration), *Paper background*, *Always on top*, *Reset position*, *Hide gadget*.
- Show it again from the tray menu with **Show desktop gadget**.
- On a GNOME Wayland session, the gadget runs through XWayland automatically, because Wayland doesn't let apps position widgets or keep them on the desktop layer.
- `claude-usage-gadget --preview gadget.png` saves a picture of the gadget with your current usage.

## Connecting your account (automatic)

The gadget tries these in order:

1. **Claude Code login.** If you use Claude Code on this machine (`claude`, then sign in), the gadget reads `~/.claude/.credentials.json`. There's nothing else to set up. If you see *"token expired"*, run `claude` once and Claude Code will refresh it.
2. **claude.ai cookie.** Choose **tray menu → Set claude.ai cookie…** or run `claude-usage-gadget --set-cookie`, then paste the value of your `sessionKey` cookie. To find it, open claude.ai, press F12, go to Application (Chrome) or Storage (Firefox), open Cookies, and copy `sessionKey`. The cookie is saved only in `~/.config/claude-usage-gadget/config.json` with permissions `600`. Treat it like a password.
   - If claude.ai blocks the request (a Cloudflare error), run `pip install --user curl_cffi`. The gadget uses it automatically.

## Staying logged in

Claude Code's access token expires after a few hours, and Claude Code only renews it while you're using it. If you mostly use claude.ai or Cowork, the token would sit expired and the gadget couldn't read your usage. So when the token has expired, the gadget renews it itself, the same way Claude Code does:
- it renews only when the token has really expired, and re-checks first in case Claude Code already renewed it
- refresh tokens work only once, so the new one is written straight back into `~/.claude/.credentials.json`, safely, and into your saved Personal/Office login
- if the renewal is refused, nothing is changed and the gadget tells you to run `claude` and type `/login`

## Terminal commands

```bash
claude-usage-gadget --once         # print usage bars in the terminal
claude-usage-gadget --json         # raw JSON (handy for scripts / status bars)
claude-usage-gadget --set-cookie   # save a claude.ai cookie
claude-usage-gadget --test-notify  # check that notifications work
claude-usage-gadget --model opus   # Claude Code model for the active mode (--model alone: show)
claude-usage-gadget --claude-live on|off|status   # Claude Code popups and status light
claude-usage-gadget --check-update # check GitHub for a new version
claude-usage-gadget --update       # install the latest version
```

## Settings

`~/.config/claude-usage-gadget/config.json` (tray menu → **Edit settings…**, then **Refresh now**):

| Key | Default | Meaning |
|---|---|---|
| `thresholds` | `[50, 75, 90, 100]` | Percentages that trigger a notification. Each fires once per reset window. |
| `check_updates` | `true` | Check GitHub once a day for a new version |
| `theme` | `"system"` | `"system"` (follow Ubuntu's light/dark style), `"light"` or `"dark"` |
| `interval_minutes` | `5` | How often to check. Don't go below about 2, because the server rate-limits fast polling. |
| `auth` | `"auto"` | `"auto"`, `"claude_code"` or `"cookie"` |
| `watch` | all `true` | Turn individual limits on or off: `five_hour`, `seven_day`, `seven_day_opus`, `seven_day_sonnet` |
| `notify_on_reset` | `true` | Notify when a limit you were alerted about resets |
| `panel_shows` | `"highest"` | What the top-bar label shows: `"highest"`, `"five_hour"` or `"seven_day"` |
| `show_label` | `true` | Show the % text next to the icon |
| `widget.enabled` | `true` | Show the illustrated desktop gadget |
| `widget.layout` | `"compact"` | `"compact"` = gauge and read-out lines; `"full"` = adds the tank and smoking chimney |
| `widget.scale` | `0.55` | Gadget size (compact 0.55 is about 330×446 px) |
| `widget.locked` | `false` | `true` = can't be dragged |
| `widget.on_top` | `true` | Keep the meter above all apps while it's shown |
| `widget.background` | `false` | Cream paper card behind the gadget |
| `widget.fps` | `20` | Animation frame rate. Lower it to save CPU. |

## How alerts behave
- If you cross several thresholds between checks (for example 40% → 92%), you get **one** notification for the highest one.
- Alerts at 90% or above use **critical** urgency, so they stay on screen until you dismiss them.
- Once the limit resets, the thresholds re-arm for the next window.
- The icon colour changes from green to yellow (50%), orange (75%) and red (90%).

## Uninstall
```bash
./uninstall.sh            # keep settings
./uninstall.sh --purge    # also delete settings, the saved cookie and saved Personal/Office logins
```

## About

Claude Usage Gadget **v2.0.0**, MIT licensed, developed by **Abishek Arunachalam**. See it any time with ⓘ in the actions bar, *About* in the right-click menu, or `claude-usage-gadget --version`.

## Note
Anthropic doesn't publish an official API for subscription limits. The gadget reads the same private usage endpoints that Claude's own apps use to show Settings → Usage. If Anthropic changes them, the gadget shows a warning instead of crashing, and an update will be needed.

## Licence

[MIT](LICENSE) © 2026 [Abishek Arunachalam](https://abishek-portfolio.vercel.app)
