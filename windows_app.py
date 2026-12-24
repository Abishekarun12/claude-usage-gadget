"""
Claude Usage Gadget — Windows and macOS app (Qt / PySide6).
Developed by Abishek Arunachalam · https://abishek-portfolio.vercel.app

Tray / menu-bar icon: left-click shows/hides the meter, right-click opens the menu,
middle-click refreshes.
The meter artwork, usage fetching, alerts, accounts and updates are shared with the Linux app
(claude_usage_gadget.py, desktop_gadget.py, accounts.py, sessions.py, updater.py).
"""

from __future__ import annotations

import json
import os
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))

if __name__ == "__main__" and sys.argv[1:2] == ["--hook"]:
    # run by Claude Code for every hook event: answer fast, without loading Qt
    try:
        import hookclient
        sys.exit(hookclient.main(sys.argv[2:]))
    except SystemExit:
        raise
    except Exception:  # noqa: BLE001  a hook must never break Claude Code
        sys.exit(0)

import cairo  # noqa: E402
from PySide6 import QtCore, QtGui, QtWidgets  # noqa: E402
from PySide6.QtNetwork import QLocalServer, QLocalSocket  # noqa: E402

import accounts  # noqa: E402
import bridge as live_bridge  # noqa: E402
import live  # noqa: E402
import models  # noqa: E402
import claude_usage_gadget as core  # noqa: E402
import desktop_gadget as art  # noqa: E402
import sessions  # noqa: E402
import updater  # noqa: E402

APP_TITLE = "Claude Usage Gadget"
SERVER_NAME = f"ClaudeUsageGadget-{os.environ.get('USERNAME') or os.environ.get('USER') or 'me'}"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
IS_MAC = sys.platform == "darwin"
LAUNCH_AGENT = os.path.expanduser("~/Library/LaunchAgents/io.github.claudeusagegadget.plist")
DEV_URL = "https://abishek-portfolio.vercel.app"
REPO_URL = f"https://github.com/{updater.REPO}"


# ------------------------------------------------------------------ drawing helpers

def surface_to_image(surf: cairo.ImageSurface, dpr: float = 1.0) -> QtGui.QImage:
    surf.flush()
    img = QtGui.QImage(bytes(surf.get_data()), surf.get_width(), surf.get_height(),
                       surf.get_stride(), QtGui.QImage.Format_ARGB32_Premultiplied).copy()
    img.setDevicePixelRatio(dpr)
    return img


def line_icon(name: str, color: str | None = None) -> QtGui.QIcon:
    size = 64
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, size, size)
    cr = cairo.Context(surf)
    art.draw_icon(cr, name, size, color)
    return QtGui.QIcon(QtGui.QPixmap.fromImage(surface_to_image(surf)))


def ring_icon(pct: float | None, color: str, dot: str | None = None) -> QtGui.QIcon:
    import math
    size = 64
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, size, size)
    cr = cairo.Context(surf)
    cr.scale(size / 24, size / 24)
    cr.set_line_width(3.4)
    cr.set_source_rgba(0.55, 0.55, 0.55, 0.55)
    cr.arc(12, 12, 9, 0, 2 * math.pi)
    cr.stroke()
    r, g, b = art.hex_rgb(color)
    cr.set_source_rgb(r, g, b)
    if pct is not None and pct > 0:
        cr.set_line_cap(cairo.LINE_CAP_ROUND)
        cr.arc(12, 12, 9, -math.pi / 2, -math.pi / 2 + 2 * math.pi * min(pct, 100) / 100)
        cr.stroke()
    cr.arc(12, 12, 3.2, 0, 2 * math.pi)
    cr.fill()
    if dot and dot in live_bridge.COLORS and dot != "idle":      # Claude Code status dot
        cr.arc(18.6, 18.6, 5.0, 0, 2 * math.pi)
        cr.set_source_rgb(1, 1, 1)
        cr.fill()
        r, g, b = art.hex_rgb(live_bridge.COLORS[dot])
        cr.set_source_rgb(r, g, b)
        cr.arc(18.6, 18.6, 3.8, 0, 2 * math.pi)
        cr.fill()
    return QtGui.QIcon(QtGui.QPixmap.fromImage(surface_to_image(surf)))


LEVEL = {"green": "#2ec27e", "yellow": "#e5a50a", "orange": "#ff7800", "red": "#e01b24",
         "grey": "#9a9996"}


# ------------------------------------------------------------------ Windows bits

def autostart_enabled() -> bool:
    if IS_MAC:
        return os.path.exists(LAUNCH_AGENT)
    if os.name != "nt":
        return False
    try:
        import winreg
        k = winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY)
        winreg.QueryValueEx(k, "ClaudeUsageGadget")
        return True
    except OSError:
        return False


def set_autostart(on: bool) -> None:
    if IS_MAC:
        if not on:
            try:
                os.remove(LAUNCH_AGENT)
            except OSError:
                pass
            return
        import plistlib
        app = updater.mac_app_bundle()
        args = ["/usr/bin/open", str(app)] if app else [sys.executable, os.path.realpath(__file__)]
        os.makedirs(os.path.dirname(LAUNCH_AGENT), exist_ok=True)
        with open(LAUNCH_AGENT, "wb") as fh:
            plistlib.dump({"Label": "io.github.claudeusagegadget", "ProgramArguments": args,
                           "RunAtLoad": True, "ProcessType": "Interactive"}, fh)
        return
    if os.name != "nt":
        return
    import winreg
    k = winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE)
    if on:
        winreg.SetValueEx(k, "ClaudeUsageGadget", 0, winreg.REG_SZ, f'"{sys.executable}"')
    else:
        try:
            winreg.DeleteValue(k, "ClaudeUsageGadget")
        except OSError:
            pass


def system_dark() -> bool:
    if os.name == "nt" or IS_MAC:
        return core.look.system_dark()
    try:
        return QtGui.QGuiApplication.styleHints().colorScheme() == QtCore.Qt.ColorScheme.Dark
    except Exception:  # noqa: BLE001
        return False


# ------------------------------------------------------------------ thread → GUI bridge

class Bridge(QtCore.QObject):
    notify = QtCore.Signal(str, str, str, object)
    call = QtCore.Signal(object)


# ------------------------------------------------------------------ the meter window

class MeterWindow(QtWidgets.QWidget):
    def __init__(self, app: "TrayApp"):
        super().__init__(None)
        self.app = app
        self.art = art.GadgetArt()
        self._drag = None
        self._last = time.monotonic()
        self.setWindowTitle("Claude Usage Gadget meter")
        self.setAttribute(QtCore.Qt.WA_TranslucentBackground)
        if IS_MAC:     # keep the meter visible while another app is in front
            self.setAttribute(QtCore.Qt.WA_MacAlwaysShowToolWindow)
        self.apply_flags()
        self.apply_size()
        self._anim = QtCore.QTimer(self)
        self._anim.timeout.connect(self.animate)
        self._anim.start(int(1000 / max(5, min(60, int(self.wcfg().get("fps", 20))))))
        self._save = QtCore.QTimer(self, singleShot=True, interval=800)
        self._save.timeout.connect(self.save_pos)

    def wcfg(self):
        return self.app.mon.cfg["widget"]

    def layout_name(self):
        return "full" if self.wcfg().get("layout") == "full" else "compact"

    def apply_flags(self):
        f = QtCore.Qt.FramelessWindowHint | QtCore.Qt.Tool
        if self.wcfg().get("on_top", True):
            f |= QtCore.Qt.WindowStaysOnTopHint
        vis = self.isVisible()
        self.setWindowFlags(f)
        if vis:
            self.show()

    def apply_size(self):
        bw, bh = art.art_size(self.layout_name())
        s = float(self.wcfg().get("scale", 0.55 if self.layout_name() == "compact" else 0.45))
        self.setFixedSize(int(bw * s), int(bh * s))

    def place(self):
        x, y = self.wcfg().get("x"), self.wcfg().get("y")
        if x is not None and y is not None:
            for scr in QtGui.QGuiApplication.screens():
                if scr.availableGeometry().adjusted(-50, -50, -100, -100).contains(int(x), int(y)):
                    self.move(int(x), int(y))
                    return
        g = QtGui.QGuiApplication.primaryScreen().availableGeometry()
        self.move(g.right() - self.width() - 24, g.top() + 24)

    def show_meter(self):
        self.place()
        self.show()
        self.raise_()
        self.activateWindow()

    def save_pos(self):
        if not self.isVisible():
            return
        p = self.pos()
        cfg = core.load_config()
        cfg["widget"]["x"], cfg["widget"]["y"] = p.x(), p.y()
        core.save_config(cfg)
        self.app.mon.cfg["widget"].update(x=p.x(), y=p.y())

    def moveEvent(self, e):
        self._save.start()
        super().moveEvent(e)

    def animate(self):
        now = time.monotonic()
        dt, self._last = min(0.2, now - self._last), now
        if self.isVisible():
            five = self.app.mon.limits.get("five_hour")
            self.art.step(dt, (five["pct"] / 100) if five else 0.0, active=bool(self.app.mon.limits))
            self.update()

    def paintEvent(self, _e):
        dpr = self.devicePixelRatioF()
        w, h = int(self.width() * dpr), int(self.height() * dpr)
        surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, w, h)
        cr = cairo.Context(surf)
        self.art.draw(cr, w, h, core.gadget_data(self.app.mon),
                      background=bool(self.wcfg().get("background", False)),
                      layout=self.layout_name())
        p = QtGui.QPainter(self)
        p.setCompositionMode(QtGui.QPainter.CompositionMode_Source)
        p.fillRect(self.rect(), QtCore.Qt.transparent)
        p.setCompositionMode(QtGui.QPainter.CompositionMode_SourceOver)
        p.drawImage(0, 0, surface_to_image(surf, dpr))
        p.end()

    def mousePressEvent(self, e):
        dpr = self.devicePixelRatioF()
        pos = e.position()
        if e.button() == QtCore.Qt.LeftButton:
            if self.art.toggle_hit(pos.x() * dpr, pos.y() * dpr):
                self.app.toggle_mode()
                return
            if self.art.live_hit(pos.x() * dpr, pos.y() * dpr):      # Claude status chip
                self.app.live_menu().exec(e.globalPosition().toPoint())
                return
            if not self.wcfg().get("locked", False):
                handle = self.windowHandle()
                if handle is not None and handle.startSystemMove():
                    return
                self._drag = e.globalPosition().toPoint() - self.frameGeometry().topLeft()
        elif e.button() == QtCore.Qt.RightButton:
            self.app.build_menu().exec(e.globalPosition().toPoint())

    def mouseMoveEvent(self, e):
        if self._drag is not None and e.buttons() & QtCore.Qt.LeftButton:
            self.move(e.globalPosition().toPoint() - self._drag)

    def mouseReleaseEvent(self, _e):
        self._drag = None

    def mouseDoubleClickEvent(self, _e):
        self.app.show_details()


# ------------------------------------------------------------------ dialogs

class DetailsDialog(QtWidgets.QDialog):
    def __init__(self, app):
        super().__init__()
        self.app = app
        self.setWindowTitle("Claude usage limits")
        self.setMinimumWidth(420)
        self.lay = QtWidgets.QVBoxLayout(self)
        self.body = QtWidgets.QVBoxLayout()
        self.lay.addLayout(self.body)
        row = QtWidgets.QHBoxLayout()
        self.foot = QtWidgets.QLabel()
        self.foot.setWordWrap(True)
        row.addWidget(self.foot, 1)
        b = QtWidgets.QPushButton("Refresh")
        b.clicked.connect(app.refresh)
        row.addWidget(b)
        self.lay.addLayout(row)

    def fill(self):
        while self.body.count():
            it = self.body.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        mon = self.app.mon
        if mon.error and not mon.limits:
            self.body.addWidget(QtWidgets.QLabel(str(mon.error)))
        for key, info in mon.limits.items():
            if not mon.cfg["watch"].get(key, True):
                continue
            t = QtWidgets.QLabel(f"<b>{core.LIMIT_NAMES[key]}</b> — {info['pct']:.0f}%")
            bar = QtWidgets.QProgressBar()
            bar.setRange(0, 100)
            bar.setValue(int(min(100, info["pct"])))
            sub = QtWidgets.QLabel(core.cap(core.fmt_reset(info["resets_at"])))
            sub.setStyleSheet("color: gray;")
            for w in (t, bar, sub):
                self.body.addWidget(w)
        bits = []
        if mon.last_ok:
            bits.append("Updated " + mon.last_ok.astimezone().strftime("%H:%M:%S"))
        bits.append(f"v{core.VERSION} · by {core.DEVELOPER}")
        self.foot.setText(" · ".join(bits))


class AccountsDialog(QtWidgets.QDialog):
    """Personal / Office settings (accounts, log out, name, icon, colour, wallpaper, browser)."""

    def __init__(self, app):
        super().__init__()
        self.app = app
        self.setWindowTitle("Personal / Office settings")
        v = QtWidgets.QVBoxLayout(self)
        title = QtWidgets.QLabel("<big><b>Personal / Office mode</b></big>")
        v.addWidget(title)
        self.live = QtWidgets.QLabel()
        self.live.setWordWrap(True)
        v.addWidget(self.live)
        cols = QtWidgets.QHBoxLayout()
        v.addLayout(cols)
        self.w = {}
        profiles = core.browser_profiles()
        for mode in accounts.MODES:
            box = QtWidgets.QGroupBox()
            g = QtWidgets.QGridLayout(box)
            w = self.w[mode] = {"box": box}
            w["title"] = QtWidgets.QLabel()
            w["email"] = QtWidgets.QLabel()
            w["save"] = QtWidgets.QPushButton("Save current login here")
            w["save"].clicked.connect(lambda _=False, m=mode: self.on_save(m))
            w["logout"] = QtWidgets.QPushButton("Log out")
            w["logout"].setStyleSheet("QPushButton{color:white;background:#d4372a;border-radius:4px;"
                                      "padding:4px 10px} QPushButton:disabled{background:#c8a49e}")
            w["logout"].clicked.connect(lambda _=False, m=mode: self.app.logout(m, self))
            w["name"] = QtWidgets.QLineEdit()
            w["name"].editingFinished.connect(lambda m=mode: self.changed(m, "name",
                                                                         self.w[m]["name"].text()))
            w["icon"] = QtWidgets.QLineEdit()
            w["icon"].setMaxLength(4)
            w["icon"].setFixedWidth(48)
            w["icon"].setToolTip("Any emoji (" + ("Ctrl + Cmd + Space" if IS_MAC else "Win + .")
                                 + " opens the emoji picker)")
            w["icon"].editingFinished.connect(lambda m=mode: self.changed(m, "icon",
                                                                         self.w[m]["icon"].text()))
            w["color"] = QtWidgets.QPushButton()
            w["color"].setFixedWidth(120)
            w["color"].clicked.connect(lambda _=False, m=mode: self.pick_color(m))
            w["wall"] = QtWidgets.QLabel()
            w["wall"].setWordWrap(True)
            choose = QtWidgets.QPushButton("Choose…")
            choose.clicked.connect(lambda _=False, m=mode: self.pick_wall(m))
            clear = QtWidgets.QPushButton("✕")
            clear.setToolTip("Don't change the wallpaper in this mode")
            clear.setFixedWidth(32)
            clear.clicked.connect(lambda _=False, m=mode: (self.changed(m, "wallpaper", ""),
                                                           self.load()))
            w["browser"] = QtWidgets.QComboBox()
            w["browser"].addItem("System default", "")
            for prof in profiles:
                w["browser"].addItem(prof["label"], prof["id"])
            w["browser"].currentIndexChanged.connect(
                lambda _i, m=mode: self.changed(m, "browser", self.w[m]["browser"].currentData()))
            w["model"] = QtWidgets.QComboBox()
            for val, name, desc in models.CHOICES:
                w["model"].addItem(name if not val else f"{name} — {desc}", val)
            w["model"].addItem("Other model name…", "__custom__")
            w["model"].setToolTip("The model new Claude Code chats use in this mode, in the terminal "
                                  "and in VS Code. Applied when you switch to it.")
            w["model"].currentIndexChanged.connect(lambda _i, m=mode: self.on_model(m))
            w["model_custom"] = QtWidgets.QLineEdit()
            w["model_custom"].setPlaceholderText("e.g. claude-opus-5-5")
            w["model_custom"].editingFinished.connect(lambda m=mode: self.on_model_custom(m))
            cap = QtWidgets.QPushButton("Use my current wallpaper")
            cap.clicked.connect(lambda _=False, m=mode: self.capture(m))
            g.addWidget(w["title"], 0, 0, 1, 4)
            r = 1
            g.addWidget(QtWidgets.QLabel("Account"), r, 0)
            g.addWidget(w["email"], r, 1, 1, 3)
            r += 1
            g.addWidget(w["save"], r, 1, 1, 2)
            g.addWidget(w["logout"], r, 3)
            r += 1
            g.addWidget(QtWidgets.QLabel("Name / icon"), r, 0)
            g.addWidget(w["name"], r, 1, 1, 2)
            g.addWidget(w["icon"], r, 3)
            r += 1
            g.addWidget(QtWidgets.QLabel("Badge colour"), r, 0)
            g.addWidget(w["color"], r, 1)
            r += 1
            g.addWidget(QtWidgets.QLabel("Wallpaper"), r, 0)
            g.addWidget(w["wall"], r, 1)
            g.addWidget(choose, r, 2)
            g.addWidget(clear, r, 3)
            r += 1
            g.addWidget(QtWidgets.QLabel("Browser"), r, 0)
            g.addWidget(w["browser"], r, 1, 1, 3)
            r += 1
            g.addWidget(QtWidgets.QLabel("Claude model"), r, 0)
            g.addWidget(w["model"], r, 1, 1, 3)
            r += 1
            g.addWidget(w["model_custom"], r, 1, 1, 3)
            r += 1
            g.addWidget(cap, r, 1, 1, 3)
            cols.addWidget(box)
        help_ = QtWidgets.QLabel(
            "<b>Setup:</b> with Claude Code logged in to your personal account press <i>Save current "
            "login here</i> under Personal. Then press <i>Log in with another account…</i>, type "
            "<tt>/login</tt> in the terminal, sign in with your company email and press <i>Save "
            "current login here</i> under Office.<br><b>Switch</b> with <i>Office mode</i> in the tray "
            "menu or the toggle on the meter: Claude Code (terminal + VS Code) and its model, the wallpaper and the "
            "badge change together.")
        help_.setWordWrap(True)
        v.addWidget(help_)
        row = QtWidgets.QHBoxLayout()
        login = QtWidgets.QPushButton("Log in with another account…")
        login.clicked.connect(self.on_login)
        row.addWidget(login)
        row.addStretch(1)
        credit = QtWidgets.QLabel(f"<small>{APP_TITLE} v{core.VERSION} · developed by "
                                  f"{core.DEVELOPER}</small>")
        credit.setStyleSheet("color: gray;")
        row.addWidget(credit)
        close = QtWidgets.QPushButton("Close")
        close.clicked.connect(self.hide)
        row.addWidget(close)
        v.addLayout(row)
        self.timer = QtCore.QTimer(self, interval=1500)
        self.timer.timeout.connect(self.refresh_status)
        self._loading = False

    def showEvent(self, e):
        self.load()
        self.refresh_status()
        self.timer.start()
        super().showEvent(e)

    def hideEvent(self, e):
        self.timer.stop()
        super().hideEvent(e)

    def load(self):
        self._loading = True
        cfg = core.load_config()
        for mode, w in self.w.items():
            m = core.mode_cfg(cfg, mode)
            name = core.mode_name(mode, cfg)
            col = core.mode_color(mode, cfg)
            w["title"].setText(f"<big><b>{core.mode_icon(mode, cfg)} {name}</b></big>"
                               + ("  <span style='color:#2ec27e'>● active</span>"
                                  if mode == core.CURRENT_MODE else ""))
            w["name"].setText(name)
            w["icon"].setText(core.mode_icon(mode, cfg))
            w["color"].setText(col)
            w["color"].setStyleSheet(f"background:{col};color:white;border-radius:4px;padding:4px")
            path = core.look.uri_to_path(m.get("wallpaper") or "")
            w["wall"].setText(os.path.basename(path) if path else "(don't change)")
            w["wall"].setToolTip(path)
            i = w["browser"].findData(m.get("browser") or "")
            w["browser"].setCurrentIndex(max(0, i))
            want = (m.get("model") or "").strip()
            i = w["model"].findData(want)
            w["model"].setCurrentIndex(i if i >= 0 else w["model"].findData("__custom__"))
            w["model_custom"].setText("" if i >= 0 else want)
            w["model_custom"].setVisible(i < 0)
        self._loading = False

    def refresh_status(self):
        try:
            st = accounts.status()
        except accounts.AccountError as e:
            self.live.setText(str(e))
            return
        who = st["live_email"] or "(no email found)"
        if not st["logged_in"]:
            self.live.setText("Claude Code is <b>not logged in</b>. Run <tt>claude</tt> and log in first.")
        elif st["active"]:
            self.live.setText(f"Claude Code is logged in as <b>{who}</b> — your "
                              f"<b>{core.mode_name(st['active'])}</b> account.")
        else:
            self.live.setText(f"Claude Code is logged in as <b>{who}</b> — not saved yet.")
        for mode, w in self.w.items():
            e = st["slots"].get(mode)
            w["email"].setText(e or "<i>not set up</i>")
            w["save"].setEnabled(st["logged_in"])
            w["logout"].setEnabled(bool(e) or st["active"] == mode)

    def changed(self, mode, key, value):
        if self._loading:
            return
        cfg = core.set_mode_setting(mode, key, value)
        self.app.mon.cfg = cfg
        if mode == core.CURRENT_MODE and key == "wallpaper":
            core.look.apply(core.mode_cfg(cfg, mode))
        if mode == core.CURRENT_MODE and key == "model":
            try:
                if models.apply(value):
                    self.app.notify_now("Claude model changed",
                                        f"New Claude Code chats use {models.label(value)}.")
            except models.ModelError as e:
                self.app.notify_now("Couldn't change the Claude model", str(e))
        self.load()
        self.app.update_ui()

    def on_model(self, mode):
        w = self.w[mode]
        val = w["model"].currentData()
        w["model_custom"].setVisible(val == "__custom__")
        if val == "__custom__":
            if not self._loading:
                w["model_custom"].setFocus()
            return
        self.changed(mode, "model", val or "")

    def on_model_custom(self, mode):
        e = self.w[mode]["model_custom"]
        val = e.text().strip()
        if self._loading or not val:
            return
        ok = models.valid(val)
        e.setStyleSheet("" if ok else "border: 1px solid #d4372a;")
        if ok and val != (core.mode_cfg(core.load_config(), mode).get("model") or ""):
            self.changed(mode, "model", val)

    def pick_color(self, mode):
        c = QtWidgets.QColorDialog.getColor(QtGui.QColor(core.mode_color(mode)), self,
                                            f"Badge colour — {core.mode_name(mode)}")
        if c.isValid():
            self.changed(mode, "color", c.name())

    def pick_wall(self, mode):
        f, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Choose a wallpaper", "",
                                                     "Images (*.png *.jpg *.jpeg *.bmp *.webp)")
        if f:
            self.changed(mode, "wallpaper", core.look.to_uri(f))

    def capture(self, mode):
        for k, val in core.look.capture().items():
            self.changed(mode, k, val)
        self.app.notify_now(f"{core.mode_name(mode)} look saved",
                            "Your current wallpaper will be used for this mode.")

    def on_save(self, mode):
        st = accounts.status()
        live = st["live_email"]
        other = "office" if mode == "personal" else "personal"
        ask = None
        if st["active"] == other:
            ask = (f"{live} is already saved as your {core.mode_name(other)} account. "
                   f"Save it as {core.mode_name(mode)} too?")
        old = st["slots"].get(mode)
        if old and old != live:
            ask = f"Replace the saved {core.mode_name(mode)} account ({old}) with {live}?"
        if ask and QtWidgets.QMessageBox.question(self, APP_TITLE, ask) != QtWidgets.QMessageBox.Yes:
            return
        try:
            accounts.save_slot(mode, accounts.live_login())
        except accounts.AccountError as e:
            QtWidgets.QMessageBox.warning(self, APP_TITLE, str(e))
            return
        if st["active"] in (None, mode) and mode == "personal":
            core.capture_look_if_empty(mode)
        self.app.notify_now(f"Saved as {core.mode_name(mode)}", live or "Saved")
        self.load()
        self.refresh_status()
        self.app.check_mode_change()

    def on_login(self):
        st = accounts.status()
        if st["logged_in"] and not st["active"]:
            if QtWidgets.QMessageBox.question(
                    self, APP_TITLE, f"Your current login ({st['live_email']}) isn't saved yet. "
                    f"Save it as {core.mode_name('personal')} first?") == QtWidgets.QMessageBox.Yes:
                accounts.save_slot("personal", accounts.live_login())
                core.capture_look_if_empty("personal")
        if not core.open_login_terminal():
            QtWidgets.QMessageBox.information(self, APP_TITLE, "Open a terminal, run claude and "
                                              "type /login.")


# ------------------------------------------------------------------ Claude live popups

def _code_box(text: str, tint: str | None = None, height: int = 220) -> QtWidgets.QPlainTextEdit:
    box = QtWidgets.QPlainTextEdit(text)
    box.setReadOnly(True)
    box.setLineWrapMode(QtWidgets.QPlainTextEdit.WidgetWidth)
    f = QtGui.QFontDatabase.systemFont(QtGui.QFontDatabase.FixedFont)
    box.setFont(f)
    lines = max(1, min(text.count("\n") + 1, 14))
    box.setFixedHeight(min(height, 14 + lines * QtGui.QFontMetrics(f).lineSpacing() + 10))
    if tint:
        box.setStyleSheet(f"QPlainTextEdit {{ background: {tint}; }}")
    return box


class LivePopup(QtWidgets.QWidget):
    """Base for the approval and question popups: header, countdown, VS Code button."""

    def __init__(self, app: "TrayApp", p, view: dict):
        super().__init__(None, QtCore.Qt.Window | QtCore.Qt.WindowStaysOnTopHint)
        self.app, self.p, self.v = app, p, view
        self.done = False
        self.setWindowTitle(view["title"])
        self.setWindowIcon(ring_icon(None, live_bridge.COLORS["waiting"]))
        self.setMinimumWidth(600)
        self.lay = QtWidgets.QVBoxLayout(self)
        mode = f" · {core.mode_icon(core.CURRENT_MODE)} {core.mode_name(core.CURRENT_MODE)}" \
            if core.CURRENT_MODE else ""
        head = QtWidgets.QLabel(f"<big><b>{_h(view['title'])}</b></big><br>"
                                f"<span style='color:gray'>📁 {_h(view['project'])}{_h(mode)} · "
                                f"<tt>{_h(view['cwd'])}</tt></span>")
        head.setWordWrap(True)
        self.lay.addWidget(head)
        self.body = QtWidgets.QVBoxLayout()
        self.lay.addLayout(self.body)
        self.count = QtWidgets.QLabel()
        self.count.setStyleSheet("color: gray;")
        self.lay.addWidget(self.count)
        self.buttons = QtWidgets.QHBoxLayout()
        self.lay.addLayout(self.buttons)
        vs = QtWidgets.QPushButton("Open in VS Code")
        vs.setToolTip("Review the project (and the file Claude wants to change) in VS Code")
        vs.clicked.connect(self.open_vscode)
        self.buttons.addWidget(vs)
        later = QtWidgets.QPushButton("Answer in Claude Code")
        later.setToolTip("Close this and answer in the terminal / VS Code instead")
        later.clicked.connect(lambda: self.finish(None))
        self.buttons.addWidget(later)
        self.buttons.addStretch(1)
        self.timer = QtCore.QTimer(self, interval=1000)
        self.timer.timeout.connect(self.tick)
        self.timer.start()
        self.tick()

    def open_vscode(self):
        if not live.open_in_vscode(self.v["cwd"], self.v.get("file", "")):
            self.app.notify_now("VS Code not found", "Install VS Code (and its `code` command), "
                                "or open the folder yourself.")

    def tick(self):
        if self.done:
            return
        left = int(self.p.remaining())
        self.count.setText(f"If you don't answer in {left // 60}:{left % 60:02d}, Claude Code asks in "
                           "the terminal / VS Code instead.")
        if left <= 0:
            self.timer.stop()

    def closeEvent(self, e):
        if not self.done:
            self.finish(None)
        e.accept()

    def finish(self, answer):
        if self.done:
            return
        self.done = True
        self.timer.stop()
        self.app.live.answer(self.p, answer)
        self.app.live_windows.pop(self.p.id, None)
        self.close()
        self.deleteLater()

    def closed_elsewhere(self):
        if not self.done:
            self.done = True
            self.timer.stop()
            self.app.live_windows.pop(self.p.id, None)
            self.close()
            self.deleteLater()

    def show_up(self):
        self.adjustSize()
        scr = QtGui.QGuiApplication.primaryScreen().availableGeometry()
        self.move(scr.center() - self.rect().center())
        self.show()
        self.raise_()
        self.activateWindow()
        QtWidgets.QApplication.alert(self)


class ApprovalWindow(LivePopup):
    def __init__(self, app, p):
        v = live.request_view(p)
        super().__init__(app, p, v)
        if v["summary"]:
            lab = QtWidgets.QLabel(f"<b>{_h(v['tool'])}</b> · {_h(v['summary'])}")
            lab.setWordWrap(True)
            self.body.addWidget(lab)
        if v["old"] or v["new"]:
            grid = QtWidgets.QGridLayout()
            for col, (name, txt, tint) in enumerate((("Before", v["old"], "#fde7e7"),
                                                     ("After", v["new"], "#e3f6ec"))):
                lab = QtWidgets.QLabel(name)
                lab.setStyleSheet("color: gray;")
                grid.addWidget(lab, 0, col)
                grid.addWidget(_code_box(txt, tint, 260), 1, col)
            self.body.addLayout(grid)
        elif v["code"]:
            self.body.addWidget(_code_box(v["code"]))
        self.choice = None
        if v["suggestions"]:
            if len(v["suggestions"]) == 1:
                lab = QtWidgets.QLabel(f"<small><b>Always allow</b> = {_h(v['suggestions'][0][0])}, so "
                                       "Claude Code won't ask about this again.</small>")
                lab.setWordWrap(True)
                self.body.addWidget(lab)
            else:
                row = QtWidgets.QHBoxLayout()
                row.addWidget(QtWidgets.QLabel("Always allow:"))
                self.choice = QtWidgets.QComboBox()
                for txt, _s in v["suggestions"]:
                    self.choice.addItem(txt)
                row.addWidget(self.choice, 1)
                self.body.addLayout(row)
        self.note = QtWidgets.QLineEdit()
        self.note.setPlaceholderText("If you reject: tell Claude why or what to do instead (optional)")
        self.body.addWidget(self.note)
        reject = QtWidgets.QPushButton("Reject")
        reject.setStyleSheet("QPushButton{color:white;background:#d4372a;border-radius:4px;padding:5px 14px}")
        reject.clicked.connect(lambda: self.finish({"behavior": "deny", "message": self.note.text().strip()}))
        self.note.returnPressed.connect(reject.click)
        self.buttons.addWidget(reject)
        if v["suggestions"]:
            always = QtWidgets.QPushButton("Always allow")
            always.setToolTip(v["suggestions"][0][0])
            always.clicked.connect(lambda: self.finish({"behavior": "allow", "updatedPermissions": [
                v["suggestions"][self.choice.currentIndex() if self.choice else 0][1]]}))
            self.buttons.addWidget(always)
        approve = QtWidgets.QPushButton("Approve")
        approve.setStyleSheet("QPushButton{color:white;background:#3584e4;border-radius:4px;padding:5px 14px}")
        approve.clicked.connect(lambda: self.finish({"behavior": "allow"}))
        self.buttons.addWidget(approve)


class QuestionWindow(LivePopup):
    def __init__(self, app, p):
        v = live.request_view(p)
        super().__init__(app, p, v)
        self.qs = v["questions"]
        self.groups: list = []
        self.others: list = []
        for q in self.qs:
            hdr = f"<span style='color:gray'>{_h(q.get('header', ''))}</span><br>" if q.get("header") else ""
            lab = QtWidgets.QLabel(f"{hdr}<b>{_h(q.get('question', ''))}</b>"
                                   + ("  <small>(pick any)</small>" if q.get("multiSelect") else ""))
            lab.setWordWrap(True)
            self.body.addWidget(lab)
            group = QtWidgets.QButtonGroup(self)
            group.setExclusive(not q.get("multiSelect"))
            for opt in q.get("options") or []:
                b = (QtWidgets.QCheckBox if q.get("multiSelect") else QtWidgets.QRadioButton)(str(opt.get("label", "")))
                group.addButton(b)
                b.toggled.connect(self.update_send)
                self.body.addWidget(b)
                if opt.get("description"):
                    d = QtWidgets.QLabel(f"<small style='color:gray'>{_h(opt['description'])}</small>")
                    d.setContentsMargins(24, 0, 0, 0)
                    d.setWordWrap(True)
                    self.body.addWidget(d)
            other = QtWidgets.QLineEdit()
            other.setPlaceholderText("Other answer (optional)")
            other.textChanged.connect(self.update_send)
            self.body.addWidget(other)
            self.body.addSpacing(8)
            self.groups.append(group)
            self.others.append(other)
        self.send = QtWidgets.QPushButton("Send answer" if len(self.qs) == 1 else "Send answers")
        self.send.setStyleSheet("QPushButton{color:white;background:#3584e4;border-radius:4px;padding:5px 14px}"
                                "QPushButton:disabled{background:#9ab8e0}")
        self.send.clicked.connect(self.on_send)
        self.buttons.addWidget(self.send)
        self.update_send()

    def picked(self) -> dict:
        return {i: [b.text() for b in g.buttons() if b.isChecked()] for i, g in enumerate(self.groups)}

    def update_send(self, *_):
        pk = self.picked()
        self.send.setEnabled(all(pk[i] or self.others[i].text().strip() for i in range(len(self.qs))))

    def on_send(self):
        self.finish({"answers": live.answers_from(self.qs, self.picked(),
                                                  {i: e.text() for i, e in enumerate(self.others)})})


def _h(text) -> str:
    import html
    return html.escape(str(text or ""))


class ContinueDialog(QtWidgets.QDialog):
    def __init__(self, app):
        super().__init__()
        self.app = app
        self.setWindowTitle("Continue a Claude Code chat")
        self.resize(720, 480)
        v = QtWidgets.QVBoxLayout(self)
        self.head = QtWidgets.QLabel()
        self.head.setWordWrap(True)
        v.addWidget(self.head)
        self.list = QtWidgets.QListWidget()
        self.list.itemDoubleClicked.connect(lambda _i: self.go(False))
        v.addWidget(self.list, 1)
        note = QtWidgets.QLabel(
            "<small><b>Continue</b> picks the chat up as it is. <b>Continue as a copy</b> leaves the "
            "original untouched. The whole conversation is sent to the active account — think twice "
            "before moving private chats to a company account. In VS Code, restart its Claude after "
            "switching and open the chat from Claude's past conversations.</small>")
        note.setWordWrap(True)
        v.addWidget(note)
        row = QtWidgets.QHBoxLayout()
        for label, fn in (("Continue", lambda: self.go(False)),
                          ("Continue as a copy", lambda: self.go(True)),
                          ("Copy command", self.copy), ("Refresh list", self.fill)):
            b = QtWidgets.QPushButton(label)
            b.clicked.connect(fn)
            row.addWidget(b)
        row.addStretch(1)
        c = QtWidgets.QPushButton("Close")
        c.clicked.connect(self.hide)
        row.addWidget(c)
        v.addLayout(row)

    def fill(self):
        st = {}
        try:
            st = accounts.status()
        except Exception:  # noqa: BLE001
            pass
        name = f"{core.mode_icon(core.CURRENT_MODE)} {core.mode_name(core.CURRENT_MODE)}" \
            if core.CURRENT_MODE else "current account"
        self.head.setText(f"<big><b>Continue a chat</b></big><br>Chats continue with <b>{name}</b> "
                          f"({st.get('live_email') or 'your current login'}).")
        self.list.clear()
        for s in sessions.recent_sessions(25):
            it = QtWidgets.QListWidgetItem(f"{s['title']}\n{s['cwd']} · {sessions.ago(s['mtime'])} · "
                                           f"{s['messages']} messages")
            it.setData(QtCore.Qt.UserRole, s)
            self.list.addItem(it)
        if self.list.count():
            self.list.setCurrentRow(0)
        else:
            self.list.addItem("No Claude Code chats found.")

    def current(self):
        it = self.list.currentItem()
        return it.data(QtCore.Qt.UserRole) if it else None

    def go(self, fork):
        s = self.current()
        if s and core.open_resume_terminal(s, fork=fork):
            self.hide()
        elif s:
            QtWidgets.QMessageBox.information(self, APP_TITLE, "That chat's folder no longer exists.")

    def copy(self):
        s = self.current()
        if s:
            cmd = (f'cd /d "{s["cwd"]}" && claude --resume {s["id"]}' if os.name == "nt"
                   else sessions.resume_command(s))
            QtWidgets.QApplication.clipboard().setText(cmd)
            self.app.notify_now("Command copied", cmd)


# ------------------------------------------------------------------ the tray app

class TrayApp(QtCore.QObject):
    def __init__(self, qapp: QtWidgets.QApplication):
        super().__init__()
        self.qapp = qapp
        core.ensure_config_file()
        self.mon = core.Monitor()
        self.busy = False
        self.pending_action = None
        self.update_rel = None
        self.dialogs = {}
        self.bridge = Bridge()
        self.bridge.notify.connect(self._show_notification)
        self.bridge.call.connect(lambda fn: fn())
        core.NOTIFY_HOOK = lambda t, b, u, actions: self.bridge.notify.emit(t, b, u, actions)
        self.dark = None
        self.apply_theme(force=True)

        self.tray = QtWidgets.QSystemTrayIcon(ring_icon(None, LEVEL["grey"]), self)
        self.tray.setToolTip(APP_TITLE)
        self.tray.activated.connect(self.on_tray)
        self.tray.messageClicked.connect(self.on_message_clicked)
        self.menu = QtWidgets.QMenu()
        self.menu.aboutToShow.connect(lambda: self.build_menu(self.menu))
        self.pending_label = None
        if not IS_MAC:
            # on macOS a context menu would take over the left click too, so the menu is
            # opened from on_tray (right-click) instead
            self.tray.setContextMenu(self.menu)
        self.tray.show()

        self.meter = MeterWindow(self)
        first_run = not core.load_config().get("_seen_windows_intro")
        if first_run or self.mon.cfg["widget"].get("show_at_login", False) or \
                not QtWidgets.QSystemTrayIcon.isSystemTrayAvailable():
            self.meter.show_meter()
        if first_run:
            cfg = core.load_config()
            cfg["_seen_windows_intro"] = True
            core.save_config(cfg)
            QtCore.QTimer.singleShot(1500, lambda: self.notify_now(
                "Claude Usage Gadget is running",
                ("Click the ring icon in the menu bar to show or hide the meter; right-click it "
                 "for all options." if IS_MAC else
                 "Click the ring icon in the taskbar corner (^) to show or hide the meter; "
                 "right-click it for all options.")))

        self.poll = QtCore.QTimer(self, singleShot=True)
        self.poll.timeout.connect(self.refresh)
        t = QtCore.QTimer(self, interval=30000)
        t.timeout.connect(self.tick)
        t.start()
        th = QtCore.QTimer(self, interval=20000)
        th.timeout.connect(self.apply_theme)
        th.start()
        QtCore.QTimer.singleShot(5000, self.after_update_notice)
        QtCore.QTimer.singleShot(60000, lambda: self.check_updates(False))
        upd = QtCore.QTimer(self, interval=6 * 3600 * 1000)
        upd.timeout.connect(lambda: self.check_updates(False))
        upd.start()
        updater.cleanup_portable_leftover()
        self.start_live()
        self.refresh()

    # ---- notifications ------------------------------------------------
    def notify_now(self, title, body, actions=None):
        self._show_notification(title, body, "normal", actions or [])

    def _show_notification(self, title, body, urgency, actions):
        icon = QtWidgets.QSystemTrayIcon.Warning if urgency == "critical" else \
            QtWidgets.QSystemTrayIcon.Information
        self.pending_action = actions[0][1] if actions else None
        self.pending_label = actions[0][0] if actions else None
        if IS_MAC:
            # unsigned apps can't rely on Qt's notifications on macOS: post through the system,
            # and offer the button at the top of the menu-bar menu instead
            if actions:
                body = f"{body} (Open the menu-bar menu to {actions[0][0].lower()}.)"
            import subprocess

            def q(t):
                return '"' + t.replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ") + '"'
            try:
                subprocess.Popen(["osascript", "-e", f"display notification {q(body)} with title {q(title)}"],
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except OSError:
                pass
            return
        if actions:
            body = f"{body}\nClick here to {actions[0][0].lower()}."
        self.tray.showMessage(title, body, icon, 15000 if urgency == "critical" else 8000)

    def on_message_clicked(self):
        fn, self.pending_action, self.pending_label = self.pending_action, None, None
        if fn:
            fn()

    # ---- polling ------------------------------------------------------
    def refresh(self):
        if self.busy:
            return
        self.busy = True
        self.poll.stop()
        self.mon.reload_config()

        def work():
            try:
                self.mon.check(notify=True)
            finally:
                self.bridge.call.emit(self.after_check)
        threading.Thread(target=work, daemon=True).start()

    def after_check(self):
        self.busy = False
        self.update_ui()
        self.poll.start(int(self.mon.next_delay_seconds() * 1000))

    def tick(self):
        self.check_mode_change()
        if self.mon.expire_stale() and not self.busy:
            QtCore.QTimer.singleShot(20000, self.refresh)
        self.update_ui()

    def update_ui(self):
        key, pct = core.panel_value(self.mon.limits, self.mon.cfg)
        if pct is None:
            self.tray.setIcon(ring_icon(None, LEVEL["grey"], core.LIVE_DOT))
        else:
            self.tray.setIcon(ring_icon(pct, LEVEL[core.level_for(pct)], core.LIVE_DOT))
        lines = [f"{core.mode_badge()}Claude usage"] + self.mon.summary_lines()
        if core.LIVE_INFO and core.LIVE_INFO.get("state") != "idle":
            lines.insert(1, "Claude: " + core.LIVE_INFO["text"])
        if self.mon.error:
            lines.append(f"⚠ {self.mon.error}")
        tip = "\n".join(lines)
        self.tray.setToolTip(tip[:120] if os.name == "nt" else tip)
        self.meter.update()
        if self.dialogs.get("details") and self.dialogs["details"].isVisible():
            self.dialogs["details"].fill()

    # ---- tray clicks ------------------------------------------------------
    def on_tray(self, reason):
        if reason == QtWidgets.QSystemTrayIcon.Trigger:
            self.toggle_meter()
        elif reason == QtWidgets.QSystemTrayIcon.MiddleClick:
            self.refresh()
        elif reason == QtWidgets.QSystemTrayIcon.Context and IS_MAC:
            self.build_menu(self.menu).popup(QtGui.QCursor.pos())

    def toggle_meter(self):
        if self.meter.isVisible():
            self.meter.hide()
        else:
            self.meter.show_meter()

    # ---- menu --------------------------------------------------------------
    def build_menu(self, menu: QtWidgets.QMenu | None = None) -> QtWidgets.QMenu:
        m = menu or QtWidgets.QMenu()
        m.clear()
        mon, cfg = self.mon, core.load_config()

        def act(text, fn, icon=None, parent=None, checkable=False, checked=False, enabled=True):
            a = QtGui.QAction(text, parent or m)
            if icon:
                a.setIcon(line_icon(icon))
            a.setCheckable(checkable)
            a.setChecked(checked)
            a.setEnabled(enabled)
            if fn:
                a.triggered.connect(lambda *_: fn())
            (parent or m).addAction(a)
            return a

        head = f"{core.mode_badge()}Claude usage" + (f" (via {mon.source})" if mon.source else "")
        act(head, None, enabled=False)
        for line in mon.summary_lines():
            act("   " + line, self.show_details)
        status = []
        if mon.last_ok:
            status.append("Updated " + mon.last_ok.astimezone().strftime("%H:%M"))
        if mon.error:
            status.append(f"⚠ {mon.error}")
        if status:
            act(" · ".join(status)[:110], None, enabled=False)
        if self.pending_action and self.pending_label:      # the last notification's button
            act(f"▶  {self.pending_label[:1].upper()}{self.pending_label[1:]}", self.on_message_clicked)
        if self.update_rel:
            act(f"⬆  Update to v{self.update_rel['version']}", lambda: self.install_update(
                self.update_rel), "front")
        m.addSeparator()
        act("Hide meter" if self.meter.isVisible() else "Show meter", self.toggle_meter, "desktop")
        act("Bring meter to front", self.meter.show_meter, "front")
        act("Refresh now", self.refresh, "refresh")
        act("Details…", self.show_details, "details")
        act("Open claude.ai usage page", lambda: self.open_url(core.USAGE_PAGE), "web")
        m.addSeparator()
        act(f"{core.mode_icon('office', cfg)} {core.mode_name('office', cfg)} mode  "
            f"(off = {core.mode_icon('personal', cfg)} {core.mode_name('personal', cfg)})",
            self.toggle_mode, None, checkable=True, checked=core.CURRENT_MODE == "office")
        act("Personal / Office settings…", self.show_accounts, "accounts")
        mdl = m.addMenu(line_icon("model"), core.model_summary())
        cur = models.current() or "default"
        group = QtGui.QActionGroup(mdl)
        for val, name, desc in models.CHOICES:
            if val:
                group.addAction(act(f"{name} — {desc}", lambda v=val: self.pick_model(v), parent=mdl,
                                    checkable=True, checked=val == cur))
        if cur not in [v for v, _n, _d in models.CHOICES]:
            act(cur, None, parent=mdl, checkable=True, checked=True)
        mdl.addSeparator()
        act("Model per account / other name…", self.show_accounts, parent=mdl)
        act("Continue a Claude Code chat…", self.show_continue, "chat")
        m.addMenu(self.live_menu(m))
        m.addSeparator()
        th = m.addMenu(line_icon("theme"), "Theme")
        for mode, label in (("system", "System (follow Windows)"), ("light", "Light"), ("dark", "Dark")):
            act(label, lambda md=mode: self.set_theme_mode(md), parent=th, checkable=True,
                checked=cfg.get("theme", "system") == mode)
        mm = m.addMenu(line_icon("desktop"), "Meter")
        sz = mm.addMenu("Size")
        base = 0.55 if self.meter.layout_name() == "compact" else 0.45
        for name, f in (("Small", 0.75), ("Medium", 1.0), ("Large", 1.3), ("Extra large", 1.7)):
            act(name, lambda f=f: self.set_widget("scale", round(base * f, 3)), parent=sz)
        w = cfg["widget"]
        act("Lock position", lambda: self.set_widget("locked", not w.get("locked")), parent=mm,
            checkable=True, checked=bool(w.get("locked")))
        act("Show tank && chimney", lambda: self.set_layout(
            "compact" if self.meter.layout_name() == "full" else "full"), parent=mm,
            checkable=True, checked=self.meter.layout_name() == "full")
        act("Always on top", lambda: self.set_widget("on_top", not w.get("on_top", True)), parent=mm,
            checkable=True, checked=bool(w.get("on_top", True)))
        act("Paper background", lambda: self.set_widget("background", not w.get("background")),
            parent=mm, checkable=True, checked=bool(w.get("background")))
        act("Show at start-up", lambda: self.set_widget("show_at_login", not w.get("show_at_login")),
            parent=mm, checkable=True, checked=bool(w.get("show_at_login")))
        act("Reset position", self.reset_position, parent=mm)
        act("Set claude.ai cookie…", self.cookie_dialog, "key")
        act("Edit settings file…", lambda: self.open_url(str(core.CONFIG_FILE)), "settings")
        if os.name == "nt" or IS_MAC:
            act("Start at login" if IS_MAC else "Start with Windows", lambda: (set_autostart(not autostart_enabled())), None,
                checkable=True, checked=autostart_enabled())
        act("Send test notification", lambda: self.notify_now(
            APP_TITLE, "Notifications are working 👍"), "bell")
        m.addSeparator()
        act("Check for updates…", lambda: self.check_updates(True), "refresh")
        act(f"About {APP_TITLE} (v{core.VERSION})", self.about, "info")
        act("Quit", self.quit, "quit")
        return m

    # ---- actions ---------------------------------------------------------
    @staticmethod
    def open_url(url):
        if url.startswith(core.CLAUDE_AI) and core.open_in_mode_browser(url, core.load_config()):
            return
        QtGui.QDesktopServices.openUrl(QtCore.QUrl(url) if "://" in url
                                       else QtCore.QUrl.fromLocalFile(url))

    def show_details(self):
        d = self.dialogs.setdefault("details", DetailsDialog(self))
        d.fill()
        d.show()
        d.raise_()

    def show_accounts(self):
        d = self.dialogs.setdefault("accounts", AccountsDialog(self))
        d.show()
        d.raise_()
        d.activateWindow()

    def show_continue(self):
        d = self.dialogs.setdefault("continue", ContinueDialog(self))
        d.fill()
        d.show()
        d.raise_()

    def cookie_dialog(self):
        key, ok = QtWidgets.QInputDialog.getText(
            None, "Set claude.ai cookie",
            "Only needed if you don't use Claude Code.\n\nIn your browser open claude.ai, press F12 → "
            "Application → Cookies → https://claude.ai,\nand copy the value of sessionKey:",
            QtWidgets.QLineEdit.Password)
        if ok and key.strip():
            cfg = core.load_config()
            core.store_session_key(cfg, key.strip())
            core.save_config(cfg)
            self.mon.state.pop("_org_id", None)
            self.refresh()

    def set_widget(self, key, value):
        cfg = core.load_config()
        cfg["widget"][key] = value
        core.save_config(cfg)
        self.mon.cfg["widget"][key] = value
        if key == "scale":
            self.meter.apply_size()
        if key == "on_top":
            self.meter.apply_flags()
        self.meter.update()

    def set_layout(self, layout):
        cfg = core.load_config()
        cfg["widget"]["layout"] = layout
        cfg["widget"]["scale"] = 0.55 if layout == "compact" else 0.45
        core.save_config(cfg)
        self.mon.cfg["widget"].update(layout=layout, scale=cfg["widget"]["scale"])
        right = self.meter.geometry().right()
        self.meter.apply_size()
        self.meter.move(right - self.meter.width(), self.meter.y())

    def reset_position(self):
        cfg = core.load_config()
        cfg["widget"]["x"] = cfg["widget"]["y"] = None
        core.save_config(cfg)
        self.mon.cfg["widget"].update(x=None, y=None)
        self.meter.place()

    # ---- theme -------------------------------------------------------------
    def set_theme_mode(self, mode):
        cfg = core.load_config()
        cfg["theme"] = mode
        core.save_config(cfg)
        self.mon.cfg["theme"] = mode
        self.apply_theme(force=True)

    def apply_theme(self, force=False):
        mode = core.load_config().get("theme", "system")
        dark = system_dark() if mode == "system" else mode == "dark"
        if force or dark != self.dark:
            self.dark = dark
            art.set_theme(dark)
            try:
                self.qapp.styleHints().setColorScheme(
                    QtCore.Qt.ColorScheme.Dark if dark else QtCore.Qt.ColorScheme.Light)
            except Exception:  # noqa: BLE001
                pass
            if hasattr(self, "meter"):
                self.meter.update()

    # ---- Personal / Office ---------------------------------------------------
    def toggle_mode(self):
        self.set_mode("office" if core.CURRENT_MODE == "personal" else "personal")

    def set_mode(self, mode):
        prev = core.CURRENT_MODE
        try:
            res = accounts.switch_to(mode)
        except accounts.AccountError as e:
            self.notify_now("Can't switch yet", str(e))
            self.show_accounts()
            return
        self.mon.cfg = core.load_config()
        self.mon.switch_mode(mode)
        changed = core.apply_mode_extras(mode, self.mon.cfg)
        self.update_ui()
        self.refresh()
        if res["changed"] or changed:
            body = f"{res['email'] or 'Account'} is now used by Claude Code in the terminal and new VS Code chats."
            if changed:
                body += " Changed: " + " and ".join(changed) + "."
            self.notify_now(f"Claude: {core.mode_icon(mode)} {core.mode_name(mode)} mode", body)
        if res["changed"]:
            self._last_switch = (time.time(), mode, prev)
            QtCore.QTimer.singleShot(2500, lambda: self.handle_vscode(mode))
            QtCore.QTimer.singleShot(5000, lambda: self.offer_continue(mode))

    def pick_model(self, value):
        try:
            changed = core.set_active_model(value)
        except models.ModelError as e:
            self.notify_now("Couldn't change the Claude model", str(e))
            return
        if changed:
            where = f" for {core.mode_name(core.CURRENT_MODE)}" if core.CURRENT_MODE else ""
            self.notify_now("Claude model changed",
                            f"New Claude Code chats{where} use {models.label(value)} (terminal and VS "
                            "Code). Open chats keep their model until you start a new one or type /model.")

    def check_mode_change(self):
        m = core.detect_mode()
        if m != core.CURRENT_MODE:
            self.mon.switch_mode(m)
            ls = getattr(self, "_last_switch", None)
            if ls and time.time() - ls[0] < 3600 and m == ls[2] and core.vscode_claude_pids():
                target = ls[1]
                self.notify_now("VS Code switched Claude back",
                                f"An open VS Code chat put your {core.mode_name(m)} login back.",
                                [(f"restart VS Code's Claude and switch to {core.mode_name(target)}",
                                  lambda: (core.restart_vscode_claude(),
                                           QtCore.QTimer.singleShot(800, lambda: self.set_mode(target))))])
            self.update_ui()
            QtCore.QTimer.singleShot(1500, self.refresh)

    def handle_vscode(self, mode):
        pids = core.vscode_claude_pids()
        if not pids:
            return
        policy = core.load_config().get("vscode_on_switch", "ask")
        name = f"{core.mode_icon(mode)} {core.mode_name(mode)}"
        if policy == "restart":
            n = core.restart_vscode_claude(pids)
            self.notify_now("VS Code Claude restarted", f"Closed {n} Claude chat process(es) so VS "
                            f"Code uses {name}. Reopen the chat to continue.")
        elif policy == "ask":
            self.notify_now("VS Code is still using your previous account",
                            f"{len(pids)} Claude chat(s) in VS Code started before the switch.",
                            [(f"restart them to use {name}", lambda: core.restart_vscode_claude())])

    def offer_continue(self, mode):
        if not core.load_config().get("offer_continue_on_switch", True):
            return
        recent = [x for x in sessions.recent_sessions(3) if time.time() - x["mtime"] < 3 * 3600]
        if recent:
            s = recent[0]
            self.notify_now(f"Continue your last chat as {core.mode_name(mode)}?",
                            f"“{s['title']}” — {os.path.basename(s['cwd'])}, {sessions.ago(s['mtime'])}.",
                            [("continue it", lambda: core.open_resume_terminal(s))])

    def logout(self, mode, parent=None):
        st = accounts.status()
        email = st["slots"].get(mode) or (st["live_email"] if st["active"] == mode else "")
        active = st["active"] == mode
        msg = (f"Log out of {core.mode_name(mode)}" + (f" ({email})" if email else "") + "?\n\n"
               "Its saved login is removed from this computer."
               + (" Claude Code in the terminal and VS Code will be logged out, because this is the "
                  "account they're using now." if active else "")
               + " Its name, wallpaper and other settings are kept.")
        if QtWidgets.QMessageBox.warning(parent, APP_TITLE, msg, QtWidgets.QMessageBox.Yes |
                                         QtWidgets.QMessageBox.Cancel) != QtWidgets.QMessageBox.Yes:
            return
        try:
            res = core.logout_mode(mode)
        except accounts.AccountError as e:
            QtWidgets.QMessageBox.warning(parent, APP_TITLE, str(e))
            return
        self.mon.cfg = core.load_config()
        self.check_mode_change()
        self.notify_now(f"Logged out of {core.mode_name(mode)}",
                        f"{res['email'] or core.mode_name(mode)} was removed from this computer.")
        if parent is not None and hasattr(parent, "refresh_status"):
            parent.refresh_status()

    # ---- updates -------------------------------------------------------------
    def check_updates(self, manual):
        if not manual and not core.load_config().get("check_updates", True):
            return

        def work():
            try:
                rel = updater.check(core.VERSION, force=manual)
                self.bridge.call.emit(lambda: self._update_result(rel, None, manual))
            except updater.UpdateError as e:
                msg = str(e)
                self.bridge.call.emit(lambda: self._update_result(None, msg, manual))
        threading.Thread(target=work, daemon=True).start()

    def _update_result(self, rel, err, manual):
        if err:
            if manual:
                self.notify_now("Couldn't check for updates", err)
            return
        self.update_rel = rel
        if not rel:
            if manual:
                self.notify_now(f"{APP_TITLE} is up to date", f"You have the latest version, v{core.VERSION}.")
            return
        self.notify_now(f"{APP_TITLE} v{rel['version']} is available",
                        (updater.short_notes(rel["notes"]) or "A new version is ready.") +
                        f"\nYou have v{core.VERSION}. (Also in the tray menu.)",
                        [("update now", lambda: self.install_update(rel))])

    def install_update(self, rel):
        self.notify_now(f"Updating to v{rel['version']}…", "Downloading and checking the update. "
                        "The app restarts by itself.")

        def work():
            try:
                path = updater.download(rel)
                if os.name == "nt":
                    updater.apply_windows(path, core.VERSION, rel["version"])
                    self.bridge.call.emit(self.quit)
                elif IS_MAC:
                    updater.apply_mac(path, core.VERSION, rel["version"])
                    self.bridge.call.emit(self.quit)
                else:
                    updater.apply(path, core.VERSION)
            except updater.UpdateError as e:
                msg = str(e)
                self.bridge.call.emit(lambda: self.notify_now("Update failed", msg))
        threading.Thread(target=work, daemon=True).start()

    def after_update_notice(self):
        f = core.XDG_CACHE / core.APP_ID / "update-result.json"
        try:
            res = json.loads(f.read_text())
            f.unlink()
        except (OSError, json.JSONDecodeError):
            return
        to = res.get("to", core.VERSION)
        self.notify_now(f"{APP_TITLE} updated to v{to}", f"You're now on v{to} (was v{res.get('from') or '?'}).",
                        [("see what's new", lambda: self.open_url(f"{updater.RELEASES_PAGE}/tag/v{to}"))])

    # ---- about / quit ----------------------------------------------------------
    def about(self):
        box = QtWidgets.QMessageBox()
        box.setWindowTitle(f"About {APP_TITLE}")
        box.setIconPixmap(ring_icon(60, LEVEL["green"]).pixmap(72, 72))
        box.setTextFormat(QtCore.Qt.RichText)
        box.setText(f"<h3>{APP_TITLE}</h3><p>Version {core.VERSION}</p>"
                    "<p>Your Claude plan limits on the desktop: a live fuel-gauge meter, alerts at the "
                    "limits you choose, and one-flip Personal ⇄ Office switching for Claude Code and "
                    "VS Code.</p>"
                    f"<p>Developed by <b>{core.DEVELOPER}</b><br>"
                    f"<a href='{DEV_URL}'>abishek-portfolio.vercel.app</a> · "
                    f"<a href='{REPO_URL}'>GitHub</a></p><p><small>{core.COPYRIGHT} · MIT licence"
                    "</small></p>")
        upd = box.addButton("Check for updates", QtWidgets.QMessageBox.ActionRole)
        box.addButton(QtWidgets.QMessageBox.Close)
        box.exec()
        if box.clickedButton() is upd:
            self.check_updates(True)

    # ---- Claude live: status + popups -------------------------------------
    def start_live(self):
        self.live_windows = {}
        self.live_shown = None
        self.live = live.Live(self.mon.cfg, self.bridge.call.emit, self.show_request, self.close_request,
                              self.on_live_changed,
                              lambda t, b, u, a: self.bridge.notify.emit(t, b, u, a))
        try:
            self.live.start()
        except OSError as e:
            core.log(f"Claude live: bridge not started: {e}")
        err = live.sync_hooks(self.mon.cfg)
        if err:
            core.log(f"Claude live: hooks not updated: {err}")
        t = QtCore.QTimer(self, interval=15000)
        t.timeout.connect(self.live.tick)
        t.start()
        self._live_timer = t
        if live.settings(self.mon.cfg)["enabled"] is None:
            QtCore.QTimer.singleShot(8000, self.offer_live)
        self.on_live_changed()

    def show_request(self, p):
        win = (QuestionWindow if p.kind == "question" else ApprovalWindow)(self, p)
        self.live_windows[p.id] = win
        win.show_up()

    def close_request(self, p):
        win = self.live_windows.pop(p.id, None)
        if win:
            win.closed_elsewhere()

    def on_live_changed(self):
        on = bool(live.settings(self.mon.cfg)["enabled"])
        state, text, n = self.live.tracker.overall()
        core.LIVE_DOT = state if on and state != "idle" else None
        core.LIVE_INFO = {"state": state, "text": text if n else "Claude Code: no activity"} if on else None
        shown = (core.LIVE_DOT, core.LIVE_INFO and core.LIVE_INFO["text"])
        if shown != self.live_shown:
            self.live_shown = shown
            self.update_ui()

    def live_label(self) -> str:
        if not live.settings(self.mon.cfg)["enabled"]:
            return "Claude Code status && popups: off"
        state, text, n = self.live.tracker.overall()
        dot = {"working": "🔵", "waiting": "🟠", "stuck": "🔴", "finished": "🟢"}.get(state, "⚪")
        return (f"{dot} Claude: {text}" if n else "⚪ Claude Code: no activity").replace("&", "&&")

    def live_menu(self, parent=None) -> QtWidgets.QMenu:
        menu = QtWidgets.QMenu(self.live_label(), parent)
        on = bool(live.settings(self.mon.cfg)["enabled"])
        if on:
            snap = self.live.tracker.snapshot()
            if not snap:
                a = menu.addAction("No Claude Code sessions right now")
                a.setEnabled(False)
            dots = {"working": "🔵", "waiting": "🟠", "stuck": "🔴", "finished": "🟢", "idle": "⚪"}
            for s in snap[:12]:
                a = menu.addAction(f"{dots[s['state']]} {live_bridge.LABELS[s['state']]} · {s['project']} — "
                                   f"{s['detail']}"[:110].replace("&", "&&"))
                a.setToolTip(s["cwd"])
                a.triggered.connect(lambda *_, c=s["cwd"]: live.open_in_vscode(c))
            for w in list(self.live_windows.values()):
                a = menu.addAction(f"▶ Show: {w.v['title']} ({w.v['project']})"[:100])
                a.triggered.connect(lambda *_, w=w: (w.show(), w.raise_(), w.activateWindow()))
            menu.addSeparator()
        tog = menu.addAction("Popups for Claude's questions and approvals, status light")
        tog.setCheckable(True)
        tog.setChecked(on)
        tog.triggered.connect(lambda checked: self.set_live(checked))
        return menu

    def set_live(self, on: bool):
        cfg = core.load_config()
        cl = cfg.setdefault("claude_live", {})
        cl["enabled"] = bool(on)
        core.save_config(cfg)
        self.mon.cfg["claude_live"] = dict(cl)
        self.live.reconfigure(self.mon.cfg)
        err = live.sync_hooks(self.mon.cfg)
        if err:
            self.notify_now("Couldn't change Claude Code's settings", err)
        elif on:
            self.notify_now("Claude Code popups are on",
                            "Questions and approvals from Claude Code now pop up here, and the icon and "
                            "meter show working / needs you / finished / stuck. It starts with your next "
                            "Claude Code session (restart open ones).")
        else:
            self.notify_now("Claude Code popups are off", "Claude Code asks in the terminal / VS Code again.")
        self.live_shown = None
        self.on_live_changed()

    def offer_live(self):
        box = QtWidgets.QMessageBox()
        box.setWindowFlag(QtCore.Qt.WindowStaysOnTopHint)
        box.setWindowTitle(APP_TITLE)
        box.setIconPixmap(ring_icon(60, LEVEL["green"], "waiting").pixmap(64, 64))
        box.setTextFormat(QtCore.Qt.RichText)
        box.setText(f"<b>New in {APP_TITLE} {core.VERSION}: answer Claude from a popup</b>")
        box.setInformativeText(
            "When Claude Code (terminal or VS Code) needs your OK or asks a question, a popup shows what "
            "it wants to do with <b>Approve</b>, <b>Always allow</b>, <b>Reject</b> and <b>Open in VS "
            "Code</b>. The icon and the meter show whether Claude is <b>working</b>, <b>needs you</b>, "
            "has <b>finished</b> or is <b>stuck</b>.<br><br>This adds hooks to Claude Code's settings "
            "(<tt>~/.claude/settings.json</tt>); your own settings are kept. If you don't answer a popup "
            "within a minute, Claude Code asks you as usual. You can turn it off from the menu.")
        on = box.addButton("Turn on", QtWidgets.QMessageBox.AcceptRole)
        box.addButton("Not now", QtWidgets.QMessageBox.RejectRole)
        box.setDefaultButton(on)
        box.exec()
        self.set_live(box.clickedButton() is on)

    def quit(self):
        try:
            self.live.stop()
        except Exception:  # noqa: BLE001
            pass
        self.tray.hide()
        self.qapp.quit()


# ------------------------------------------------------------------ entry point

def attach_console() -> None:
    """The windowed exe has no console: borrow the one it was started from, so
    `ClaudeUsageGadget.exe --version` / `--mode office` / `--once` print their output."""
    if os.name != "nt" or sys.stdout is not None:
        return
    import ctypes
    import msvcrt
    k32 = ctypes.windll.kernel32
    k32.GetStdHandle.restype = ctypes.c_void_p
    h = k32.GetStdHandle(-11)                  # redirected to a file or pipe?
    if h and h != ctypes.c_void_p(-1).value and k32.GetFileType(ctypes.c_void_p(h)) in (1, 3):
        try:
            sys.stdout = sys.stderr = open(msvcrt.open_osfhandle(h, os.O_WRONLY), "w",
                                           encoding="utf-8", errors="replace", closefd=False)
            return
        except OSError:
            pass
    if k32.AttachConsole(-1):
        sys.stdout = open("CONOUT$", "w", encoding="utf-8", errors="replace")
        sys.stderr = sys.stdout
        sys.stdin = open("CONIN$", "r", encoding="utf-8", errors="replace")
    else:
        sys.stdout = sys.stderr = open(os.devnull, "w")


def send_to_running(cmd: str) -> bool:
    s = QLocalSocket()
    s.connectToServer(SERVER_NAME)
    if not s.waitForConnected(500):
        return False
    s.write(cmd.encode())
    s.flush()
    s.waitForBytesWritten(500)
    s.disconnectFromServer()
    return True


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    # command-line options (version, --mode, --update, …) are handled by the shared core
    if argv and argv[0] != "--cmd":
        attach_console()
        return core.main(argv)
    core.CURRENT_MODE = core.detect_mode()
    qapp = QtWidgets.QApplication(sys.argv[:1])
    qapp.setQuitOnLastWindowClosed(False)
    qapp.setApplicationName(APP_TITLE)
    qapp.setWindowIcon(ring_icon(60, LEVEL["green"]))
    cmd = argv[1] if len(argv) > 1 else "show"
    if cmd == "after-update":           # restarted by the updater: wait for the old copy to close
        for _ in range(60):
            probe = QLocalSocket()
            probe.connectToServer(SERVER_NAME)
            if not probe.waitForConnected(200):
                break
            probe.disconnectFromServer()
            time.sleep(0.25)
    elif send_to_running(cmd):          # already running: e.g. Start-menu click shows the meter
        return 0
    QLocalServer.removeServer(SERVER_NAME)
    server = QLocalServer()
    server.listen(SERVER_NAME)
    app = TrayApp(qapp)
    commands = {
        "show": app.meter.show_meter, "toggle": app.toggle_meter, "menu": lambda: app.build_menu(
            app.menu).popup(QtGui.QCursor.pos()),
        "accounts": app.show_accounts, "continue": app.show_continue, "about": app.about,
        "details": app.show_details, "refresh": app.refresh, "check-updates": lambda: app.check_updates(True),
        "mode-office": lambda: app.set_mode("office"), "mode-personal": lambda: app.set_mode("personal"),
        "mode-toggle": app.toggle_mode, "quit": app.quit,
    }

    def on_conn():
        c = server.nextPendingConnection()
        c.waitForReadyRead(500)
        name = bytes(c.readAll()).decode(errors="ignore").strip()
        c.disconnectFromServer()
        fn = commands.get(name)
        if fn:
            QtCore.QTimer.singleShot(0, fn)
    server.newConnection.connect(on_conn)
    return qapp.exec()


if __name__ == "__main__":
    sys.exit(main())
