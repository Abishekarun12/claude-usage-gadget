# Changelog

All notable changes to Claude Usage Gadget. Versions follow [semantic versioning](https://semver.org/).
The release workflow uses the section for each version as its GitHub release notes.

## [2.0.0] - 2026-12-10

### Added
- **Claude model per account**: pick Opus, Sonnet, Haiku, Fable, Opus plan + Sonnet, the account default or any model name for Personal and for Office. Switching mode switches Claude Code's model too (terminal and VS Code). Quick model switch in the actions bar, the menus and `--model`.
- **Mac app** (Apple Silicon, macOS 12+): DMG, menu-bar icon, the desktop meter, alerts, Personal / Office switching through the Keychain with per-mode wallpaper, Continue a chat in Terminal, start at login, and self-updates.
- **Windows 10/11 app**: installer (`ClaudeUsageGadget-Setup.exe`, per-user, no admin) and portable exe. Tray icon, the same desktop meter, alerts, Personal / Office switching with per-mode wallpaper, Continue a chat, log out per account, light/dark, and self-updates.
- Desktop meter in the style of a fuel gauge: gauge with pump, read-out lines, optional tank with a smoking chimney.
- Compact see-through meter; clicks on empty parts go through to the desktop. Lock position, Always on top, sizes.
- GNOME top-bar button: left-click shows or hides the meter, right-click opens the actions bar, middle-click refreshes.
- Light and dark mode, following Ubuntu's style by default.
- Personal / Office mode: one toggle switches the Claude Code login (terminal and VS Code), wallpaper, accent colour and badge.
- Per-mode customisation: name, icon, badge colour, wallpaper, accent colour, browser profile.
- Restart offer for VS Code Claude chats after switching, and a warning if VS Code writes the old login back.
- Continue a Claude Code chat on the other account (resume or fork).
- Log out of each account.
- Automatic renewal of Claude Code's expired login, with back-off when Anthropic rate-limits.
- Updates from GitHub Releases: daily check, notification with Update now / What's new / Skip, SHA-256 verified install.
- About window, `--diagnose`, `--check-update`, `--update`, `--mode`, `--logout`, `--preview`.

### Fixed
- An ended 5-hour window now shows 0 % ("Starts with your first message"), as on claude.ai.
- Clicking the top-bar icon to close the panel no longer reopens it.

## [1.0.0] - 2026-12-08

### Added
- First version: tray icon with usage percentages and desktop notifications at 50 / 75 / 90 / 100 %.
