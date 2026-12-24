"""
Desktop gadget artwork for Claude Usage Gadget.

Draws the "fuel gauge + tank + smoke chimney" illustration with Cairo:

  * Gauge  -> remaining 5-hour session limit (needle moves from F towards E)
  * Tank   -> remaining weekly limit (liquid level drops as you use it)
  * Chimney smoke -> gets thicker, faster and darker as usage rises
  * Pipes  -> labelled read-outs of each limit with exact percentages

All drawing happens in a fixed 1536 x 1000 "design space" and is scaled to the
window size, so the gadget looks the same at any size.
"""

from __future__ import annotations

import math
import random

import cairo

BASE_W, BASE_H = 1536, 1000
OY = 130  # vertical offset of the illustration (room above for smoke)

# visible region of the design space for each layout: (x0, y0, width, height)
#   full    = gauge + tank + chimney + pipes
#   compact = only the gauge ("meter") and the three read-out lines
STRIP = 64  # room at the bottom for the "Claude: working / finished / stuck" chip
LAYOUTS = {
    "full": (0, 0, BASE_W, BASE_H + STRIP),
    "compact": (100, 18, 600, 812 + STRIP),
}
LIVE_COLORS = {"working": "#3584e4", "waiting": "#ff7800", "stuck": "#e01b24",
               "finished": "#2ec27e", "idle": "#9a9996"}


def art_size(layout: str) -> tuple[int, int]:
    _, _, w, h = LAYOUTS.get(layout, LAYOUTS["full"])
    return w, h

# palette taken from the reference illustration
PAPER = "#f6ecd8"
PAPER_EDGE = "#e7d6b6"
INK = "#4a3b30"
INK_SOFT = "#6b4a2a"
FACE = "#fbf4e6"
RED = "#d4572a"
ORANGE = "#e8732e"
TANK_TOP = "#f3c160"
TANK_TOP2 = "#eaa63e"
LIQUID = "#e46a2c"
LIQUID2 = "#d0521f"
BRASS = "#b07a3e"
LABEL = "#f5ddb0"
LABEL_EDGE = "#8a6a45"
SHADOW = "#e6cfa3"
METAL = "#4a3b30"      # gauge ring, pipes, hub, chimney cap
SPECK = "#8a6a45"      # paper texture
GOOD = "#3c8f5a"       # < 50 %
WARN = "#c27a12"       # 50–74 %
LABEL_TEXT = "#4a3b30"
COLLAR = "#6b4a2a"     # pipe collars, filler cap

# ---- themes ------------------------------------------------------------------
LIGHT_THEME = dict(
    PAPER="#f6ecd8", PAPER_EDGE="#e7d6b6", INK="#4a3b30", INK_SOFT="#6b4a2a",
    FACE="#fbf4e6", LABEL="#f5ddb0", LABEL_EDGE="#8a6a45", SHADOW="#e6cfa3",
    METAL="#4a3b30", SPECK="#8a6a45", GOOD="#3c8f5a", WARN="#c27a12", RED="#d4572a",
    LABEL_TEXT="#4a3b30", COLLAR="#6b4a2a",
)
DARK_THEME = dict(
    PAPER="#221d19", PAPER_EDGE="#3b322b", INK="#f1e6d6", INK_SOFT="#cdb89e",
    FACE="#2e2722", LABEL="#3a3129", LABEL_EDGE="#a27c51", SHADOW="#15110e",
    METAL="#6f5c4d", SPECK="#f3e2c8", GOOD="#62c58a", WARN="#eaa845", RED="#ec6a3c",
    LABEL_TEXT="#f1e6d6", COLLAR="#5c4a3c",
)
IS_DARK = False


def set_theme(dark: bool) -> None:
    """Switch the palette used by all drawing functions (light/dark)."""
    global IS_DARK
    globals().update(DARK_THEME if dark else LIGHT_THEME)
    IS_DARK = bool(dark)


def hex_rgb(h: str) -> tuple[float, float, float]:
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))  # type: ignore


def src(cr, h: str, a: float = 1.0):
    r, g, b = hex_rgb(h)
    cr.set_source_rgba(r, g, b, a)


def mix(h1: str, h2: str, t: float) -> tuple[float, float, float]:
    a, b = hex_rgb(h1), hex_rgb(h2)
    t = max(0.0, min(1.0, t))
    return tuple(a[i] + (b[i] - a[i]) * t for i in range(3))  # type: ignore


def rrect(cr, x, y, w, h, r):
    r = min(r, w / 2, h / 2)
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    cr.arc(x + r, y + r, r, math.pi, 1.5 * math.pi)
    cr.close_path()


def ellipse(cr, cx, cy, rx, ry):
    cr.save()
    cr.translate(cx, cy)
    cr.scale(rx, ry)
    cr.arc(0, 0, 1, 0, 2 * math.pi)
    cr.restore()


def text(cr, s, x, y, size, color=None, bold=True, serif=False, align="left",
         alpha=1.0, spacing=0.0):
    color = INK if color is None else color
    cr.select_font_face("DejaVu Serif" if serif else "DejaVu Sans",
                        cairo.FONT_SLANT_NORMAL,
                        cairo.FONT_WEIGHT_BOLD if bold else cairo.FONT_WEIGHT_NORMAL)
    cr.set_font_size(size)
    if spacing:
        widths = [cr.text_extents(ch).x_advance for ch in s]
        total = sum(widths) + spacing * (len(s) - 1)
    else:
        total = cr.text_extents(s).x_advance
    if align == "center":
        x -= total / 2
    elif align == "right":
        x -= total
    src(cr, color, alpha)
    if spacing:
        for ch, w in zip(s, widths):
            cr.move_to(x, y)
            cr.show_text(ch)
            x += w + spacing
    else:
        cr.move_to(x, y)
        cr.show_text(s)
    return total


class Smoke:
    __slots__ = ("x", "y", "r", "age", "life", "vx", "vy", "dark", "ember")

    def __init__(self, x, y, intensity, ember=False):
        self.x = x + random.uniform(-6, 6)
        self.y = y
        self.r = (12 + 10 * intensity) * random.uniform(0.8, 1.2) if not ember else random.uniform(3, 5)
        self.age = 0.0
        self.life = random.uniform(3.0, 4.2) if not ember else random.uniform(1.0, 1.8)
        self.vx = random.uniform(8, 22) + 10 * intensity
        self.vy = -(38 + 55 * intensity) * random.uniform(0.85, 1.15)
        if ember:
            self.vx = random.uniform(-25, 25)
            self.vy = -random.uniform(80, 140)
        self.dark = min(1.0, intensity * random.uniform(0.85, 1.1))
        self.ember = ember


class GadgetArt:
    """Stateful painter (keeps smoke particles & animation phase)."""

    CHIMNEY_X = 990
    CHIMNEY_TOP = 0  # in illustration coords (before OY offset)

    def __init__(self):
        self.t = 0.0
        self.smoke: list[Smoke] = []
        self._emit_acc = 0.0
        rnd = random.Random(7)
        self.specks = [(rnd.uniform(0, BASE_W), rnd.uniform(0, BASE_H),
                        rnd.uniform(0.6, 2.2), rnd.uniform(0.03, 0.09)) for _ in range(520)]

    # ------------------------------------------------------------------ state
    def step(self, dt: float, intensity: float, active: bool = True):
        """Advance the animation. intensity 0..1 (usage of the 5-hour limit)."""
        self.t += dt
        if active:
            rate = 1.6 + 9.0 * intensity  # puffs / second
            self._emit_acc += dt * rate
            while self._emit_acc >= 1:
                self._emit_acc -= 1
                self.smoke.append(Smoke(self.CHIMNEY_X, self.CHIMNEY_TOP + OY - 4, intensity))
                if intensity >= 0.9 and random.random() < 0.35:
                    self.smoke.append(Smoke(self.CHIMNEY_X, self.CHIMNEY_TOP + OY, intensity, True))
        wind = 6 * math.sin(self.t * 0.6)
        alive = []
        for p in self.smoke:
            p.age += dt
            if p.age >= p.life:
                continue
            p.x += (p.vx + wind) * dt
            p.y += p.vy * dt
            if not p.ember:
                p.r += (20 + 14 * p.dark) * dt
                p.vy *= (1 - 0.12 * dt)
            alive.append(p)
        self.smoke = alive[-260:]

    def warm_up(self, intensity: float, seconds: float = 4.0):
        for _ in range(int(seconds * 30)):
            self.step(1 / 30, intensity)

    # ------------------------------------------------------------------ draw
    def draw(self, cr, width: float, height: float, data: dict, background: bool = True,
             layout: str = "full", halo: bool | None = None):
        """
        data = {
          "gauge_pct": float|None, "gauge_name": str, "gauge_reset": str,
          "tank_pct": float|None,  "tank_name": str,
          "pipes": [(label, pct|None), x3],
          "message": str|None, "footer": str
        }
        """
        x0, y0, W, H = LAYOUTS.get(layout, LAYOUTS["full"])
        compact = layout == "compact"
        # floating on the wallpaper: add light outlines (off when a host draws its own card)
        self.halo = (not background) if halo is None else halo
        cr.save()
        s = min(width / W, height / H)
        cr.translate((width - W * s) / 2, (height - H * s) / 2)
        cr.scale(s, s)
        cr.translate(-x0, -y0)
        cr.set_line_join(cairo.LINE_JOIN_ROUND)

        def card():
            rrect(cr, x0 + 4, y0 + 4, W - 8, H - 8, 40 if compact else 56)

        card()
        if background:
            src(cr, PAPER)
            cr.fill_preserve()
            cr.save()
            cr.clip_preserve()
            for x, y, r, a in self.specks:
                src(cr, SPECK, a * (0.6 if IS_DARK else 1.0))
                cr.arc(x, y, r, 0, 2 * math.pi)
                cr.fill()
            cr.restore()
            card()  # path isn't saved by save()
            src(cr, PAPER_EDGE)
            cr.set_line_width(4)
            cr.stroke_preserve()
        cr.clip()

        if compact:
            self._draw_stubs(cr, data.get("pipes") or [])
            self._draw_gauge(cr, data)
        else:
            self._draw_smoke(cr)  # behind the chimney
            cr.save()
            cr.translate(0, OY)
            self._draw_tank(cr, data.get("tank_pct"))
            self._draw_pipes(cr, data.get("pipes") or [])
            self._draw_gauge(cr, data)
            cr.restore()

        self._draw_live(cr, x0, y0, W, H, data.get("claude"))
        footer = data.get("footer_short" if compact else "footer")
        if footer and background:
            text(cr, footer, x0 + W - 36, y0 + H - 18, 18, INK_SOFT, bold=False,
                 align="right", alpha=0.6)
        cr.restore()

    # ------------------------------------------------------------------ parts
    def _draw_live(self, cr, x0, y0, W, H, info):
        """Pill at the bottom: what Claude Code is doing (working / needs you / stuck…)."""
        self.live_rect = None
        if not info or not info.get("state"):
            return
        state = info["state"]
        label = (info.get("text") or state.title())[:42]
        col = LIVE_COLORS.get(state, LIVE_COLORS["idle"])
        cr.select_font_face("DejaVu Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        cr.set_font_size(21)
        tw = cr.text_extents(label).x_advance
        bh = 40
        bw = min(W - 40, tw + 70)
        bx, by = x0 + (W - bw) / 2, y0 + H - STRIP - 20 + (STRIP - bh) / 2
        rrect(cr, bx, by, bw, bh, bh / 2)
        src(cr, FACE, 0.92)
        cr.fill_preserve()
        src(cr, col, 0.9)
        cr.set_line_width(3)
        cr.stroke()
        # the dot pulses while Claude works or waits for you
        pulse = 0.55 + 0.45 * math.sin(self.t * 5) if state in ("working", "waiting") else 1.0
        src(cr, col, 0.25 * pulse)
        cr.arc(bx + 26, by + bh / 2, 13, 0, 2 * math.pi)
        cr.fill()
        src(cr, col, pulse)
        cr.arc(bx + 26, by + bh / 2, 8, 0, 2 * math.pi)
        cr.fill()
        cr.save()
        rrect(cr, bx, by, bw - 14, bh, bh / 2)
        cr.clip()
        text(cr, label, bx + 46, by + bh / 2 + 7, 21, INK, align="left")
        cr.restore()
        ax, ay = cr.user_to_device(bx, by)
        ex, ey = cr.user_to_device(bx + bw, by + bh)
        self.live_rect = (min(ax, ex), min(ay, ey), max(ax, ex), max(ay, ey))

    def live_hit(self, x: float, y: float) -> bool:
        r = getattr(self, "live_rect", None)
        return bool(r and r[0] <= x <= r[2] and r[1] <= y <= r[3])

    def _draw_gauge(self, cr, data):
        pct = data.get("gauge_pct")
        cx, cy, R = 380, 300, 262
        remaining = None if pct is None else max(0.0, min(1.0, 1 - pct / 100))

        # ground shadow (only on the paper card)
        if not getattr(self, "halo", False):
            src(cr, SHADOW, 0.85)
            ellipse(cr, cx - 20, cy + 228, 245, 20)
            cr.fill()

        # face
        src(cr, FACE)
        cr.arc(cx, cy, R - 10, 0, 2 * math.pi)
        cr.fill()

        # thick ring, open at the bottom like the drawing
        if getattr(self, "halo", False):
            src(cr, FACE, 0.35)
            cr.set_line_width(36)
            cr.set_line_cap(cairo.LINE_CAP_ROUND)
            cr.arc(cx, cy, R, math.radians(118), math.radians(62 + 360))
            cr.stroke()
        src(cr, METAL)
        cr.set_line_width(26)
        cr.set_line_cap(cairo.LINE_CAP_ROUND)
        cr.arc(cx, cy, R, math.radians(118), math.radians(62 + 360))
        cr.stroke()
        src(cr, "#ffffff", 0.18)
        cr.set_line_width(5)
        cr.arc(cx, cy, R - 7, math.radians(160), math.radians(290))
        cr.stroke()

        a0, a1 = 200, 340  # E .. F (degrees, cairo clockwise from +x)

        # red reserve zone near E
        src(cr, RED)
        cr.set_line_width(16)
        cr.set_line_cap(cairo.LINE_CAP_BUTT)
        cr.arc(cx, cy, R - 62, math.radians(a0 - 2), math.radians(a0 + 16))
        cr.stroke()

        # ticks
        n = 16
        for i in range(n + 1):
            ang = math.radians(a0 + (a1 - a0) * i / n)
            major = i % 4 == 0
            r_out = R - 40
            r_in = R - (78 if major else 60)
            cr.set_line_width(9 if major else 4)
            cr.set_line_cap(cairo.LINE_CAP_ROUND)
            src(cr, RED if i <= 1 else INK)
            cr.move_to(cx + r_in * math.cos(ang), cy + r_in * math.sin(ang))
            cr.line_to(cx + r_out * math.cos(ang), cy + r_out * math.sin(ang))
            cr.stroke()

        text(cr, "E", cx + (R - 100) * math.cos(math.radians(186)) - 14,
             cy + (R - 100) * math.sin(math.radians(186)) + 34, 46, RED)
        text(cr, "F", cx + (R - 100) * math.cos(math.radians(354)) - 10,
             cy + (R - 100) * math.sin(math.radians(354)) + 34, 46, INK)

        # needle (gentle wobble when nearly empty)
        if remaining is None:
            ang = math.radians(a0 - 4)
            ncol = "#9a9996"
        else:
            wob = math.sin(self.t * 18) * 0.8 if remaining <= 0.1 else math.sin(self.t * 1.3) * 0.3
            ang = math.radians(a0 + (a1 - a0) * remaining + wob)
            ncol = RED if remaining <= 0.25 else (ORANGE if remaining <= 0.5 else RED)
        L = R - 70
        px, py = -math.sin(ang), math.cos(ang)
        cr.move_to(cx + px * 10, cy + py * 10)
        cr.line_to(cx + L * math.cos(ang), cy + L * math.sin(ang))
        cr.line_to(cx - px * 10, cy - py * 10)
        cr.close_path()
        src(cr, ncol)
        cr.fill()
        # hub
        src(cr, METAL)
        cr.arc(cx, cy, 30, 0, 2 * math.pi)
        cr.fill()
        src(cr, "#8c7a6a")
        cr.arc(cx - 2, cy - 2, 10, 0, 2 * math.pi)
        cr.fill()

        # fuel pump icon
        x, y = cx - 14, cy + 62
        src(cr, INK)
        rrect(cr, x, y, 28, 42, 4)
        cr.fill()
        rrect(cr, x - 4, y + 38, 36, 8, 2)
        cr.fill()
        src(cr, FACE)
        rrect(cr, x + 5, y + 6, 18, 12, 2)
        cr.fill()
        src(cr, INK)
        cr.set_line_width(4)
        cr.move_to(x + 28, y + 10)
        cr.curve_to(x + 42, y + 10, x + 40, y + 30, x + 44, y + 34)
        cr.line_to(x + 44, y + 18)
        cr.stroke()

        text(cr, "USAGE LIMIT", cx, cy + 150, 26, INK, align="center", spacing=3)

        # Personal / Office badge (name + colour are customisable)
        mode = data.get("mode")
        if isinstance(mode, str):
            mode = {"text": mode, "color": "#3d6fb0" if mode == "OFFICE" else GOOD}
        if mode and mode.get("text"):
            label = mode["text"][:14]
            cr.select_font_face("DejaVu Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
            cr.set_font_size(20)
            tw = sum(cr.text_extents(ch).x_advance for ch in label) + 2 * (len(label) - 1)
            bw, bh = tw + 34, 34
            rrect(cr, cx - bw / 2, cy - 112, bw, bh, bh / 2)
            src(cr, mode.get("color") or GOOD)
            cr.fill()
            text(cr, label, cx, cy - 88, 20, "#ffffff", align="center", spacing=2)

        # Personal ⇄ Office toggle switch under the gauge
        tog = data.get("toggle")
        self.toggle_rect = None
        if tog:
            self._draw_toggle(cr, cx, cy + 262, tog)

        msg = data.get("message")
        if pct is None:
            text(cr, msg or "Connecting…", cx, cy + 186, 22, "#8c7a6a", align="center", bold=False)
        else:
            col = RED if pct >= 75 else (WARN if pct >= 50 else GOOD)
            text(cr, f"{data.get('gauge_name', '5-hour')} · {pct:.0f}% used", cx, cy + 186, 26,
                 col, align="center")
            text(cr, data.get("gauge_reset", ""), cx, cy + 213, 20, INK_SOFT, align="center",
                 bold=False)

        # "shaking" strokes when almost empty (like the reference drawing)
        if pct is not None and pct >= 90:
            j = 3 * math.sin(self.t * 25)
            src(cr, "#e0a24a")
            cr.set_line_width(4)
            cr.set_line_cap(cairo.LINE_CAP_ROUND)
            for (x1, y1, x2, y2) in [(118, 120, 138, 140), (135, 92, 150, 118), (162, 76, 172, 102),
                                     (650, 470, 676, 450), (660, 500, 690, 488)]:
                cr.move_to(x1 + j, y1)
                cr.line_to(x2 + j, y2)
                cr.stroke()

    def _draw_toggle(self, cr, cx, cy, tog):
        """🏠 [ ◯━━ ] 💼  — knob slides smoothly; click area is remembered for hit-testing."""
        on = bool(tog.get("office"))
        target = 1.0 if on else 0.0
        pos = getattr(self, "_knob", target)
        pos += (target - pos) * 0.35          # ease towards the new side each frame
        if abs(pos - target) < 0.01:
            pos = target
        self._knob = pos
        tw, th = 96, 40
        x0, y0 = cx - tw / 2, cy - th / 2
        pc, oc = tog.get("pcolor") or GOOD, tog.get("ocolor") or "#3d6fb0"
        r1, g1, b1 = hex_rgb(pc)
        r2, g2, b2 = hex_rgb(oc)
        if getattr(self, "halo", False):
            rrect(cr, x0 - 66, y0 - 6, tw + 132, th + 12, (th + 12) / 2)
            src(cr, FACE, 0.55)
            cr.fill()
        rrect(cr, x0, y0, tw, th, th / 2)
        cr.set_source_rgb(r1 + (r2 - r1) * pos, g1 + (g2 - g1) * pos, b1 + (b2 - b1) * pos)
        cr.fill_preserve()
        src(cr, METAL, 0.5)
        cr.set_line_width(2)
        cr.stroke()
        kx = x0 + th / 2 + (tw - th) * pos
        src(cr, "#000000", 0.18)
        cr.arc(kx, cy + 2, th / 2 - 5, 0, 2 * math.pi)
        cr.fill()
        src(cr, "#ffffff")
        cr.arc(kx, cy, th / 2 - 5, 0, 2 * math.pi)
        cr.fill()
        # side icons, the active one highlighted
        for name, x, active, col in (("home", x0 - 44, not on, pc), ("office", x0 + tw + 12, on, oc)):
            cr.save()
            cr.translate(x, cy - 16)
            draw_icon(cr, name, 32, col if active else INK_SOFT)
            cr.restore()
        # remember where it is on screen (device coords) for clicks
        ax, ay = cr.user_to_device(x0 - 50, y0 - 8)
        bx, by = cr.user_to_device(x0 + tw + 50, y0 + th + 8)
        self.toggle_rect = (min(ax, bx), min(ay, by), max(ax, bx), max(ay, by))

    def toggle_hit(self, x: float, y: float) -> bool:
        r = getattr(self, "toggle_rect", None)
        return bool(r and r[0] <= x <= r[2] and r[1] <= y <= r[3])

    def _tank_path(self, cr):
        rrect(cr, 810, 100, 670, 310, 135)

    def _draw_tank(self, cr, pct):
        # ground shadow
        src(cr, SHADOW, 0.85)
        ellipse(cr, 1145, 425, 330, 16)
        cr.fill()

        # chimney (drawn first so the tank overlaps its base)
        cx = self.CHIMNEY_X
        top = self.CHIMNEY_TOP
        body_w = 56
        src(cr, "#9c4a2c")
        cr.rectangle(cx - body_w / 2, top + 14, body_w, 100 - top)
        cr.fill()
        # bricks
        src(cr, "#efd9b5", 0.55)
        cr.set_line_width(2)
        for i, yy in enumerate(range(int(top) + 28, 104, 14)):
            cr.move_to(cx - body_w / 2, yy)
            cr.line_to(cx + body_w / 2, yy)
            off = 0 if i % 2 else body_w / 2 / 2
            for xx in range(-int(body_w / 2) + int(off), int(body_w / 2), int(body_w / 2)):
                cr.move_to(cx + xx, yy)
                cr.line_to(cx + xx, yy - 14)
        cr.stroke()
        src(cr, "#000000", 0.12)
        cr.rectangle(cx + body_w / 2 - 12, top + 14, 12, 100 - top)
        cr.fill()
        # cap
        src(cr, METAL)
        rrect(cr, cx - body_w / 2 - 10, top, body_w + 20, 18, 4)
        cr.fill()
        # soot glow at the top when busy
        src(cr, "#2b2420", 0.6)
        ellipse(cr, cx, top + 2, body_w / 2 + 2, 5)
        cr.fill()

        # tank body
        self._tank_path(cr)
        g = cairo.LinearGradient(0, 100, 0, 410)
        g.add_color_stop_rgb(0, *hex_rgb(TANK_TOP))
        g.add_color_stop_rgb(1, *hex_rgb(TANK_TOP2))
        cr.set_source(g)
        cr.fill()

        # liquid = remaining weekly allowance
        frac = 0.0 if pct is None else max(0.0, min(1.0, 1 - pct / 100))
        y_top, y_bot = 112, 400
        level = y_bot - (y_bot - y_top) * frac
        cr.save()
        self._tank_path(cr)
        cr.clip()
        cr.move_to(800, 420)
        cr.line_to(800, level)
        steps = 60
        for i in range(steps + 1):
            x = 800 + 690 * i / steps
            y = level + 5 * math.sin(x / 38 + self.t * 2.2) + 2 * math.sin(x / 13 - self.t * 3.1)
            cr.line_to(x, y)
        cr.line_to(1490, 420)
        cr.close_path()
        lg = cairo.LinearGradient(0, level, 0, 410)
        lg.add_color_stop_rgb(0, *hex_rgb(LIQUID))
        lg.add_color_stop_rgb(1, *hex_rgb(LIQUID2))
        cr.set_source(lg)
        cr.fill()
        # surface highlight
        src(cr, "#fff6e4", 0.85)
        cr.set_line_width(3)
        for i in range(steps + 1):
            x = 800 + 690 * i / steps
            y = level + 5 * math.sin(x / 38 + self.t * 2.2) + 2 * math.sin(x / 13 - self.t * 3.1)
            (cr.move_to if i == 0 else cr.line_to)(x, y)
        cr.stroke()
        # inner rim shading + top gloss
        src(cr, "#b5561f", 0.25)
        cr.set_line_width(26)
        self._tank_path(cr)
        cr.stroke()
        src(cr, "#ffffff", 0.18)
        rrect(cr, 880, 120, 520, 26, 13)
        cr.fill()
        cr.restore()

        src(cr, "#a65a24", 0.6)
        cr.set_line_width(3)
        self._tank_path(cr)
        cr.stroke()

        # filler cap
        src(cr, "#c98b3c")
        cr.rectangle(1222, 84, 66, 22)
        cr.fill()
        src(cr, COLLAR)
        rrect(cr, 1208, 62, 94, 28, 5)
        cr.fill()
        src(cr, "#3a2a1c", 0.6)
        cr.set_line_width(2)
        for xx in range(1216, 1300, 8):
            cr.move_to(xx, 66)
            cr.line_to(xx, 86)
        cr.stroke()

        # % label on the tank
        if pct is not None:
            left = max(0, 100 - pct)
            if left >= 22:   # inside the liquid
                text(cr, f"Weekly · {left:.0f}% left", 1145, 378, 30, "#fff6e4",
                     align="center", alpha=0.95)
            else:            # liquid too low: write above it
                text(cr, f"Weekly · {left:.0f}% left", 1145, 250, 30, "#8a3a14",
                     align="center", alpha=0.9)

        # brackets
        src(cr, "#7a5a3a")
        for bx in (942, 1306):
            rrect(cr, bx, 366, 44, 52, 4)
            cr.fill()
        src(cr, "#5a4028")
        for bx in (930, 1294):
            cr.rectangle(bx, 410, 68, 10)
            cr.fill()

    def _draw_pipes(self, cr, pipes):
        xs = (1000, 1145, 1290)
        ys = (620, 700, 780)  # label centre lines
        while len(pipes) < 3:
            pipes = list(pipes) + [("—", None)]
        for i, (x, ly) in enumerate(zip(xs, ys)):
            label, pct = pipes[i]
            bend = 46
            # path: from tank down, then left into the label
            def path():
                cr.move_to(x, 418)
                cr.line_to(x, ly - bend)
                cr.arc(x - bend, ly - bend, bend, 0, math.pi / 2)
                cr.line_to(600, ly)

            cr.set_line_cap(cairo.LINE_CAP_BUTT)
            if getattr(self, "halo", False):
                path()
                src(cr, FACE, 0.55)
                cr.set_line_width(36)
                cr.stroke()
            path()
            src(cr, METAL)
            cr.set_line_width(28)
            cr.stroke()
            path()
            src(cr, "#8c7a6a", 0.45)
            cr.set_line_width(6)
            cr.stroke()
            # flowing liquid inside the pipe (speed ~ usage)
            if pct is not None and pct > 0:
                path()
                r, g, b = mix("#f0b060", RED, pct / 100)
                cr.set_source_rgba(r, g, b, 0.75)
                cr.set_line_width(8)
                cr.set_dash([14, 22], -self.t * (30 + 160 * pct / 100))
                cr.stroke()
                cr.set_dash([])

            # fittings
            src(cr, BRASS)
            cr.rectangle(x - 20, 418, 40, 18)
            cr.fill()
            for fy in (440, 515) if ly - bend > 520 else (440,):
                src(cr, "#5a4a3c")
                cr.rectangle(x - 19, fy, 38, 14)
                cr.fill()
            # valve wheel
            vy = 478
            if vy < ly - bend:
                src(cr, RED)
                cr.set_line_width(7)
                cr.arc(x, vy, 25, 0, 2 * math.pi)
                cr.stroke()
                cr.set_line_width(5)
                spin = self.t * (0.6 + 2.5 * (pct or 0) / 100) if pct else 0
                for k in range(4):
                    a = spin + k * math.pi / 2 + math.pi / 4
                    cr.move_to(x, vy)
                    cr.line_to(x + 22 * math.cos(a), vy + 22 * math.sin(a))
                cr.stroke()
                src(cr, "#8a2f12")
                cr.arc(x, vy, 7, 0, 2 * math.pi)
                cr.fill()

            self._draw_label(cr, i, label, pct, ly)

    def _draw_label(self, cr, i, label, pct, ly):
        # collar + label
        src(cr, COLLAR)
        rrect(cr, 570, ly - 22, 40, 44, 5)
        cr.fill()
        src(cr, "#3a2a1c", 0.5)
        cr.set_line_width(2)
        for xx in (582, 596):
            cr.move_to(xx, ly - 22)
            cr.line_to(xx, ly + 22)
        cr.stroke()

        lx, lw, lh = 238, 335, 64
        rrect(cr, lx, ly - lh / 2, lw, lh, 14)
        src(cr, LABEL)
        cr.fill_preserve()
        src(cr, LABEL_EDGE)
        cr.set_line_width(3.5)
        cr.stroke()
        src(cr, "#ffffff", 0.08 if IS_DARK else 0.35)
        rrect(cr, lx + 10, ly - lh / 2 + 6, lw - 20, 10, 5)
        cr.fill()
        text(cr, label, lx + 22, ly + 13, 36, LABEL_TEXT, serif=True)
        if pct is not None:
            col = RED if pct >= 75 else (WARN if pct >= 50 else GOOD)
            text(cr, f"{pct:.0f}%", lx + lw - 20, ly + 13, 34, col, align="right")
        else:
            text(cr, "—", lx + lw - 20, ly + 13, 34, "#a08c76", align="right")

        # speed lines (move faster with usage)
        spd = 0 if pct is None else pct / 100
        src(cr, "#e2a24f", 0.8)
        cr.set_line_cap(cairo.LINE_CAP_ROUND)
        cr.set_line_width(4)
        for k, (dy, ln) in enumerate(((-16, 70), (0, 100), (16, 60))):
            off = (math.sin(self.t * (2 + 6 * spd) + k + i) * 10) if pct else 0
            cr.move_to(lx - 24 - ln + off, ly + dy)
            cr.line_to(lx - 24 + off * 0.3, ly + dy)
            cr.stroke()


    def _draw_stubs(self, cr, pipes):
        """Compact layout: three read-out lines with short pipe stubs (no tank)."""
        pipes = list(pipes)
        while len(pipes) < 3:
            pipes.append(("—", None))
        for i, ly in enumerate((620, 700, 780)):
            label, pct = pipes[i]
            x_end = 664

            def path():
                cr.move_to(600, ly)
                cr.line_to(x_end, ly)

            cr.set_line_cap(cairo.LINE_CAP_BUTT)
            if getattr(self, "halo", False):
                path()
                src(cr, FACE, 0.55)
                cr.set_line_width(36)
                cr.stroke()
            path()
            src(cr, METAL)
            cr.set_line_width(28)
            cr.stroke()
            path()
            src(cr, "#8c7a6a", 0.45)
            cr.set_line_width(6)
            cr.stroke()
            if pct is not None and pct > 0:
                path()
                r, g, b = mix("#f0b060", RED, pct / 100)
                cr.set_source_rgba(r, g, b, 0.8)
                cr.set_line_width(8)
                cr.set_dash([10, 14], -self.t * (20 + 90 * pct / 100))
                cr.stroke()
                cr.set_dash([])
            # brass end cap
            src(cr, BRASS)
            rrect(cr, x_end - 4, ly - 20, 24, 40, 5)
            cr.fill()
            src(cr, "#3a2a1c", 0.45)
            cr.set_line_width(2)
            cr.move_to(x_end + 8, ly - 20)
            cr.line_to(x_end + 8, ly + 20)
            cr.stroke()
            self._draw_label(cr, i, label, pct, ly)

    def _draw_smoke(self, cr):
        for p in self.smoke:
            life = p.age / p.life
            if p.ember:
                a = (1 - life) * 0.9
                r, g, b = mix("#ffd27a", RED, life)
                cr.set_source_rgba(r, g, b, a)
                cr.arc(p.x, p.y, p.r * (1 - life * 0.5), 0, 2 * math.pi)
                cr.fill()
                continue
            fade_in = min(1.0, p.age / 0.35)
            top_fade = max(0.0, min(1.0, (p.y - 8) / 110))  # soften at the card's top edge
            a = fade_in * top_fade * (1 - life) ** 1.3 * (0.30 + 0.45 * p.dark)
            r, g, b = mix("#d8d0c4", "#4e4640", p.dark)
            grad = cairo.RadialGradient(p.x, p.y, 0, p.x, p.y, p.r)
            grad.add_color_stop_rgba(0, r, g, b, a)
            grad.add_color_stop_rgba(0.6, r, g, b, a * 0.6)
            grad.add_color_stop_rgba(1, r, g, b, 0)
            cr.set_source(grad)
            cr.arc(p.x, p.y, p.r, 0, 2 * math.pi)
            cr.fill()


def render_png(path: str, data: dict, intensity: float, scale: float = 0.6,
               transparent: bool = False, layout: str = "full"):
    """Render a still image (used for previews/tests)."""
    bw, bh = art_size(layout)
    w, h = int(bw * scale), int(bh * scale)
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, w, h)
    cr = cairo.Context(surf)
    art = GadgetArt()
    art.warm_up(intensity)
    art.draw(cr, w, h, data, background=not transparent, layout=layout)
    surf.write_to_png(path)


# --------------------------------------------------------------------------- #
# Hand-drawn toolbar icons (same ink style as the artwork; no icon theme needed)
# --------------------------------------------------------------------------- #

def draw_icon(cr, name: str, size: float = 24, color: str | None = None):
    """Draw a 24x24-grid line icon scaled to `size`."""
    color = INK if color is None else color
    cr.save()
    cr.scale(size / 24, size / 24)
    src(cr, color)
    cr.set_line_width(2.0)
    cr.set_line_cap(cairo.LINE_CAP_ROUND)
    cr.set_line_join(cairo.LINE_JOIN_ROUND)
    pi = math.pi
    if name == "refresh":
        a0, a1, r = -pi * 0.30, pi * 1.30, 7.0
        cr.arc(12, 12, r, a0, a1)
        cr.stroke()
        ex, ey = 12 + r * math.cos(a1), 12 + r * math.sin(a1)
        tx, ty = -math.sin(a1), math.cos(a1)        # clockwise tangent at the end
        nx, ny = math.cos(a1), math.sin(a1)         # outward normal
        tip = (ex + tx * 2.2, ey + ty * 2.2)
        cr.move_to(tip[0] - tx * 4.5 + nx * 3.2, tip[1] - ty * 4.5 + ny * 3.2)
        cr.line_to(*tip)
        cr.line_to(tip[0] - tx * 4.5 - nx * 3.2, tip[1] - ty * 4.5 - ny * 3.2)
        cr.stroke()
    elif name == "details":
        for y in (7, 12, 17):
            cr.arc(5, y, 1.3, 0, 2 * pi)
            cr.fill()
            cr.move_to(9, y)
            cr.line_to(19, y)
            cr.stroke()
    elif name == "web":
        cr.arc(12, 12, 8, 0, 2 * pi)
        cr.stroke()
        cr.save()
        cr.translate(12, 12)
        cr.scale(3.6, 8)
        cr.arc(0, 0, 1, 0, 2 * pi)
        cr.restore()
        cr.stroke()
        cr.move_to(4, 12)
        cr.line_to(20, 12)
        cr.stroke()
    elif name == "desktop":
        rrect(cr, 3, 4, 18, 12, 2)
        cr.stroke()
        cr.move_to(12, 16)
        cr.line_to(12, 19.5)
        cr.move_to(8, 20)
        cr.line_to(16, 20)
        cr.stroke()
        cr.arc(12, 10, 2.6, pi * 0.9, pi * 2.1)  # little gauge on the screen
        cr.stroke()
        cr.move_to(12, 10)
        cr.line_to(14, 8.4)
        cr.stroke()
    elif name == "front":
        cr.move_to(5, 4.5)
        cr.line_to(19, 4.5)
        cr.stroke()
        cr.move_to(12, 20)
        cr.line_to(12, 9)
        cr.move_to(7.5, 13.5)
        cr.line_to(12, 9)
        cr.line_to(16.5, 13.5)
        cr.stroke()
    elif name == "key":
        cr.arc(8, 12, 4, 0, 2 * pi)
        cr.stroke()
        cr.move_to(12, 12)
        cr.line_to(20, 12)
        cr.move_to(17, 12)
        cr.line_to(17, 15)
        cr.move_to(20, 12)
        cr.line_to(20, 15.5)
        cr.stroke()
    elif name == "settings":
        teeth = 8
        cr.new_path()
        for i in range(teeth * 2):
            a = i * pi / teeth
            r = 8.6 if i % 2 == 0 else 6.6
            for da in (-0.17, 0.17):
                x, y = 12 + r * math.cos(a + da), 12 + r * math.sin(a + da)
                if i == 0 and da < 0:
                    cr.move_to(x, y)
                else:
                    cr.line_to(x, y)
        cr.close_path()
        cr.stroke()
        cr.arc(12, 12, 2.8, 0, 2 * pi)
        cr.stroke()
    elif name == "bell":
        cr.move_to(6, 16.5)
        cr.curve_to(7.5, 14.5, 7, 12, 7, 10)
        cr.curve_to(7, 6.8, 9.2, 4.8, 12, 4.8)
        cr.curve_to(14.8, 4.8, 17, 6.8, 17, 10)
        cr.curve_to(17, 12, 16.5, 14.5, 18, 16.5)
        cr.close_path()
        cr.stroke()
        cr.arc(12, 18.6, 1.8, 0, pi)
        cr.stroke()
    elif name == "theme":
        cr.arc(12, 12, 8, 0, 2 * pi)
        cr.stroke()
        cr.arc(12, 12, 8, -pi / 2, pi / 2)  # filled half = light/dark
        cr.close_path()
        cr.fill()
    elif name == "home":
        cr.move_to(4, 11.5)
        cr.line_to(12, 4.5)
        cr.line_to(20, 11.5)
        cr.stroke()
        cr.move_to(6.5, 10)
        cr.line_to(6.5, 19.5)
        cr.line_to(17.5, 19.5)
        cr.line_to(17.5, 10)
        cr.stroke()
        rrect(cr, 10.2, 14, 3.6, 5.5, 0.8)
        cr.stroke()
    elif name == "office":
        rrect(cr, 3.5, 8, 17, 11.5, 2)
        cr.stroke()
        rrect(cr, 9, 4.5, 6, 3.5, 1)
        cr.stroke()
        cr.move_to(3.5, 13)
        cr.line_to(20.5, 13)
        cr.stroke()
        cr.rectangle(10.8, 12, 2.4, 2.4)
        cr.fill()
    elif name == "accounts":
        cr.arc(9, 8.5, 3.2, 0, 2 * pi)
        cr.stroke()
        cr.arc(9, 19.5, 6, pi * 1.1, pi * 1.9)
        cr.stroke()
        cr.arc(16.5, 9.5, 2.6, 0, 2 * pi)
        cr.stroke()
        cr.arc(16.5, 19, 4.8, pi * 1.2, pi * 1.85)
        cr.stroke()
    elif name == "chat":
        cr.move_to(5, 5)
        cr.line_to(19, 5)
        cr.curve_to(20.2, 5, 21, 5.8, 21, 7)
        cr.line_to(21, 14)
        cr.curve_to(21, 15.2, 20.2, 16, 19, 16)
        cr.line_to(10, 16)
        cr.line_to(6, 19.5)
        cr.line_to(6, 16)
        cr.line_to(5, 16)
        cr.curve_to(3.8, 16, 3, 15.2, 3, 14)
        cr.line_to(3, 7)
        cr.curve_to(3, 5.8, 3.8, 5, 5, 5)
        cr.close_path()
        cr.stroke()
        cr.move_to(8, 10.5)                # arrow: "continue"
        cr.line_to(15.5, 10.5)
        cr.move_to(13, 8)
        cr.line_to(15.5, 10.5)
        cr.line_to(13, 13)
        cr.stroke()
    elif name == "model":                  # a four-point spark: "which Claude model"
        cr.move_to(12, 3)
        cr.curve_to(12.6, 8.6, 15.4, 11.4, 21, 12)
        cr.curve_to(15.4, 12.6, 12.6, 15.4, 12, 21)
        cr.curve_to(11.4, 15.4, 8.6, 12.6, 3, 12)
        cr.curve_to(8.6, 11.4, 11.4, 8.6, 12, 3)
        cr.close_path()
        cr.stroke()
        cr.arc(18.5, 5.5, 1.3, 0, 2 * pi)
        cr.fill()
    elif name == "info":
        cr.arc(12, 12, 8.5, 0, 2 * pi)
        cr.stroke()
        cr.arc(12, 7.8, 1.3, 0, 2 * pi)
        cr.fill()
        cr.move_to(12, 11)
        cr.line_to(12, 16.5)
        cr.stroke()
    elif name == "quit":
        cr.arc(12, 13, 7.5, -pi * 0.28, pi * 1.28)
        cr.stroke()
        cr.move_to(12, 3.5)
        cr.line_to(12, 11)
        cr.stroke()
    cr.restore()


def icon_surface(name: str, size: int = 22, color: str | None = None, scale: int = 2):
    """Cairo surface for a Gtk.Image (rendered at 2x for sharp HiDPI)."""
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, size * scale, size * scale)
    cr = cairo.Context(surf)
    cr.scale(scale, scale)
    draw_icon(cr, name, size, color)
    surf.set_device_scale(scale, scale)
    return surf
