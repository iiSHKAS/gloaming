"""The GameSir Tarantula 8K drawing for the on-screen pad.

Same artist interface as pad_art_ps5 / pad_art_xbox: draw(cr, held, axes, accent, on_accent, scheme).
The shell keeps the Tarantula's own orange; pressed parts light up in the accent colour. The Home button wears
the GameSir eagle (gloaming/data/tarantula_logo.png).

Besides the standard pad buttons the Tarantula has extra ones. They are named below in EXTRA_KEYS and are lit
whenever `held` reports that name, so wiring a new evdev code only means adding it to that table.
Coordinates are in a 1000x780 box (the preview's), cropped to X0..X1 / Y0..Y1.
"""

from __future__ import annotations

import math
import re
from functools import lru_cache
from importlib.resources import files

from . import tarantula_extras
from .pad_art_ps5 import _mix, _smooth

X0, Y0, X1, Y1 = 92, 66, 908, 716
SIZE = (X1 - X0, Y1 - Y0)
DISPLAY_SCALE = .5

# Extra Tarantula buttons -> the name tarantula_extras reports (Capture is the small centre button).
EXTRA_KEYS = {"C1": "BTN_C1", "C2": "BTN_C2", "C3": "BTN_C3", "C4": "BTN_C4",
              "T1": "BTN_T1", "T2": "BTN_T2", "T3": "BTN_T3",
              "L4": "BTN_L4", "R4": "BTN_R4", "SHARE": "BTN_CAPTURE"}

# The extra buttons (C1-C4, T1-T3, L4/R4, M, Share) are hidden until the pad reports them.
SHOW_EXTRAS = True
EXTRA_LABELS = {"L4", "R4"}

ORANGE = (1.0, .40, .23)
FACE = {"BTN_NORTH": (740, 263, "Y"), "BTN_WEST": (695, 307, "X"),
        "BTN_EAST": (785, 307, "B"), "BTN_SOUTH": (740, 351, "A")}
STICKS = {"ls": (382, 413, "BTN_THUMBL"), "rs": (618, 413, "BTN_THUMBR")}

BODY = ("M302 188C250 177 200 195 176 239C147 290 131 371 119 449C108 515 102 603 119 657"
        "C130 692 160 704 190 692C222 679 240 642 255 601L284 528C294 502 314 493 348 493H652"
        "C686 493 706 502 716 528L745 601C760 642 778 679 810 692C840 704 870 692 881 657"
        "C898 603 892 515 881 449C869 371 853 290 824 239C800 195 750 177 698 188C641 202 359 202 302 188Z")
FACE_PLATE = ("M300 195C247 185 202 205 182 248C162 290 172 334 210 358L310 425C335 444 354 470 391 471"
              "C434 474 448 456 474 456H526C552 456 566 474 609 471C646 470 665 444 690 425L790 358"
              "C828 334 838 290 818 248C798 205 753 185 700 195C629 217 371 217 300 195Z")
# Shoulder hardware, drawn for the left side; the right side is the mirror image. Black plastic like the
# real pad, with chamfered corners rather than round blobs.
TRIGGER = [(204, 188), (199, 142), (215, 113), (250, 99), (288, 98), (308, 110), (314, 132), (308, 172)]
BUMPER = [(186, 240), (197, 205), (225, 181), (270, 166), (322, 163), (339, 173), (335, 197), (291, 197),
          (251, 203), (221, 219), (204, 246)]
# T3 is the black GAMESIR strip at the top centre. T1 / T2 sit level on the top edge, one past each end of it.
T3_PATH = "M349 184H651L612 226Q500 255 388 226Z"
T_SIDE = (("T1", 372), ("T2", 628))     # (label, centre x); both at y 170

DPAD_KEYS = {"BTN_DPAD_UP": "M245 255H275V291L260 304L245 291Z", "BTN_DPAD_DOWN": "M245 359H275V323L260 310L245 323Z",
             "BTN_DPAD_LEFT": "M208 292V322H244L257 307L244 292Z", "BTN_DPAD_RIGHT": "M312 292V322H276L263 307L276 292Z"}
DPAD_MARKS = {"BTN_DPAD_UP": "M255 270L260 263L265 270Z", "BTN_DPAD_DOWN": "M255 344L260 351L265 344Z",
              "BTN_DPAD_LEFT": "M225 302L218 307L225 312Z", "BTN_DPAD_RIGHT": "M295 302L302 307L295 312Z"}

# (label, key, cx, cy, w, h, radius): the back paddles, shown on the grips.
EXTERNAL = (("L4", EXTRA_KEYS["L4"], 160, 600, 66, 40, 12), ("R4", EXTRA_KEYS["R4"], 840, 600, 66, 40, 12))
_MACRO_SLOTS = ((348, 226, 32), (398, 258, 32), (602, 258, -32), (652, 226, -32))   # left to right
MACROS = tuple((name, EXTRA_KEYS[name], *slot) for name, slot in zip(tarantula_extras.MACRO_ORDER, _MACRO_SLOTS))
SMALL = (("BTN_SELECT", 458, "view"), ("SHARE", 500, "share"), ("BTN_START", 542, "menu"))


_TOKEN = re.compile(r"([MLHVCQZ])|(-?\d+(?:\.\d+)?)")


def _path(cr, d: str) -> None:
    """Trace an absolute SVG path (M L H V C Q Z) into the cairo context."""
    tokens = [(m.group(1), m.group(2)) for m in _TOKEN.finditer(d)]
    cmd, nums, x, y, start = None, [], 0.0, 0.0, (0.0, 0.0)
    cr.new_path()

    def flush():
        nonlocal x, y, start
        n = [float(v) for v in nums]
        if cmd == "M":
            cr.move_to(*n[:2]); x, y = n[:2]; start = (x, y)
        elif cmd == "L":
            cr.line_to(*n[:2]); x, y = n[:2]
        elif cmd == "H":
            cr.line_to(n[0], y); x = n[0]
        elif cmd == "V":
            cr.line_to(x, n[0]); y = n[0]
        elif cmd == "C":
            cr.curve_to(*n[:6]); x, y = n[4:6]
        elif cmd == "Q":
            cr.curve_to(x + 2 / 3 * (n[0] - x), y + 2 / 3 * (n[1] - y),
                        n[2] + 2 / 3 * (n[0] - n[2]), n[3] + 2 / 3 * (n[1] - n[3]), n[2], n[3]); x, y = n[2:4]
        elif cmd == "Z":
            cr.close_path(); x, y = start

    arity = {"M": 2, "L": 2, "H": 1, "V": 1, "C": 6, "Q": 4, "Z": 0}
    for letter, number in tokens:
        if letter:
            if cmd == "Z" or (cmd and not nums and arity[cmd] == 0):
                flush()
            cmd, nums = letter, []
            if letter == "Z":
                flush()
            continue
        nums.append(number)
        if len(nums) == arity[cmd]:
            flush()
            nums = []
            if cmd == "M":
                cmd = "L"


def _rr(cr, x, y, w, h, r) -> None:
    r = min(r, w / 2, h / 2)
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
    cr.close_path()


def _text(cr, label, x, y, size, colour, weight=1) -> None:
    cr.select_font_face("sans-serif", 0, weight)
    cr.set_font_size(size)
    ext = cr.text_extents(label)
    cr.set_source_rgb(*colour)
    cr.move_to(x - ext.width / 2 - ext.x_bearing, y - ext.height / 2 - ext.y_bearing)
    cr.show_text(label)
    cr.new_path()


@lru_cache(maxsize=1)
def _logo():
    import cairo
    return cairo.ImageSurface.create_from_png(str(files("gloaming") / "data" / "tarantula_logo.png"))


@lru_cache(maxsize=4)
def _logo_at(pixels: int):
    """The logo at the size it is shown: scaling it down every frame took most of the frame."""
    import cairo
    logo = _logo()
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, pixels, pixels)
    cr = cairo.Context(surface)
    cr.scale(pixels / logo.get_width(), pixels / logo.get_width())
    cr.set_source_surface(logo, 0, 0)
    cr.get_source().set_filter(cairo.FILTER_BEST)
    cr.paint()
    return surface


def draw(cr, held, axes, accent, on_accent, scheme) -> None:
    import cairo

    lit = _mix(accent, (1, 1, 1), .55)
    dark_glyph = (.24, .13, .10)

    def glow(trace, t, width=6):
        if t <= 0:
            return
        for extra, alpha in ((width * 3, .10), (width * 2, .16), (width * 1.2, .28)):
            cr.save(); trace()
            cr.set_source_rgba(*accent, alpha * t)
            cr.set_line_width(extra); cr.set_line_join(cairo.LINE_JOIN_ROUND); cr.stroke(); cr.restore()

    def halo(x, y, radius, t):
        if t <= 0:
            return
        g = cairo.RadialGradient(x, y, radius * .4, x, y, radius * 2.1)
        g.add_color_stop_rgba(0, *accent, .55 * t); g.add_color_stop_rgba(1, *accent, 0)
        cr.set_source(g); cr.arc(x, y, radius * 2.1, 0, 2 * math.pi); cr.fill()

    def plastic(trace, t):
        """Fill a black-plastic part: soft vertical gradient, a bevel highlight along its top, a crisp 2-unit rim."""
        glow(trace, t, 4)
        trace()
        x1, y1, x2, y2 = cr.fill_extents()
        g = cairo.LinearGradient(0, y1, 0, y2)
        g.add_color_stop_rgb(0, *_mix((.25, .25, .27), lit, t)); g.add_color_stop_rgb(1, *_mix((.08, .08, .09), lit, t * .85))
        cr.set_source(g); cr.fill_preserve()
        cr.save(); cr.clip_preserve()
        bevel = cairo.LinearGradient(0, y1, 0, y1 + 12)
        bevel.add_color_stop_rgba(0, 1, 1, 1, .16 * (1 - t)); bevel.add_color_stop_rgba(1, 1, 1, 1, 0)
        cr.set_source(bevel); cr.fill_preserve(); cr.restore()
        cr.set_source_rgb(*_mix((.40, .40, .43), (1, 1, 1), t * .5)); cr.set_line_width(2)
        cr.set_line_join(cairo.LINE_JOIN_ROUND); cr.stroke()

    def caption(text, x, y, size, t, angle=0.0):
        cr.save(); cr.translate(x, y); cr.rotate(math.radians(angle))
        _text(cr, text, 0, 0, size, dark_glyph if t > .5 else (.70, .72, .76), 1)
        cr.restore()

    def part(points, left, t, text, at, size, rounds=1, angle=0.0):
        pts = _smooth([(x if left else 1000 - x, y) for x, y in points], rounds)

        def trace():
            cr.new_path()
            for index, (px, py) in enumerate(pts):
                (cr.move_to if index == 0 else cr.line_to)(px, py)
            cr.close_path()

        plastic(trace, t)
        caption(text, at[0] if left else 1000 - at[0], at[1], size, t, angle if left else -angle)

    def external(text, key, cx, cy, w, h, r):
        if text in EXTRA_LABELS and not SHOW_EXTRAS:
            return
        t = held(key)
        plastic(lambda: _rr(cr, cx - w / 2, cy - h / 2, w, h, r), t)
        caption(text, cx, cy, 18, t)

    # Triggers: behind the shell, rising above the shoulders.
    for left in (True, False):
        amount = max(axes.get("lt" if left else "rt", (0.0, 0.0))[0], held("BTN_TL2" if left else "BTN_TR2"))
        part(TRIGGER, left, amount, "LT" if left else "RT", (257, 132), 22)

    # Shell: soft shadow, gradient, grip sheen.
    for offset, alpha in ((16, .06), (11, .09), (6, .13)):
        cr.save(); cr.translate(0, offset); _path(cr, BODY); cr.set_source_rgba(0, 0, 0, alpha); cr.fill(); cr.restore()
    _path(cr, BODY)
    body = cairo.LinearGradient(120, 190, 700, 700)
    body.add_color_stop_rgb(0, 1, .54, .35); body.add_color_stop_rgb(.22, 1, .40, .22)
    body.add_color_stop_rgb(.68, .97, .33, .14); body.add_color_stop_rgb(1, .78, .23, .06)
    cr.set_source(body); cr.fill_preserve()
    cr.set_source_rgb(1, .67, .46); cr.set_line_width(2); cr.stroke()

    cr.save()
    _path(cr, BODY); cr.clip()
    for flip in (False, True):
        cr.save()
        if flip:
            cr.translate(1000, 0); cr.scale(-1, 1)
        _path(cr, "M128 345Q198 360 290 480L223 702H99Z")
        grip = cairo.LinearGradient(100, 345, 290, 700)
        grip.add_color_stop_rgba(0, 1, .57, .36, .55); grip.add_color_stop_rgba(.35, 1, .46, .26, .05)
        grip.add_color_stop_rgba(1, .56, .14, .05, .25)
        cr.set_source(grip); cr.fill(); cr.restore()
    cr.restore()

    # Face plate with its plus-sign texture.
    _path(cr, FACE_PLATE)
    fg = cairo.LinearGradient(0, 190, 0, 470)
    fg.add_color_stop_rgb(0, 1, .51, .32); fg.add_color_stop_rgb(1, 1, .44, .28)
    cr.set_source(fg); cr.fill_preserve()
    _path(cr, FACE_PLATE)
    cr.set_source_rgba(1, .69, .55, .5); cr.set_line_width(2); cr.stroke()

    # Bumpers: chamfered black plates along the shoulder edge, in front of the shell.
    for left in (True, False):
        part(BUMPER, left, held("BTN_TL" if left else "BTN_TR"), "LB" if left else "RB", (270, 186), 20)

    # T1 / T2: level keys on the top edge, either side of the strip.
    if SHOW_EXTRAS:
        for name, cx in T_SIDE:
            t = held(EXTRA_KEYS[name])
            plastic(lambda cx=cx: _rr(cr, cx - 29, 158, 58, 24, 7), t)
            caption(name, cx, 170, 16, t)

    # T3 (the GAMESIR strip) with the RGB underline.
    _path(cr, "M356 196H644L609 237Q500 264 391 237Z")
    cr.set_source_rgb(.45, .35, .52); cr.set_line_width(6); cr.stroke()
    t = held(EXTRA_KEYS["T3"]) if SHOW_EXTRAS else 0.0
    glow(lambda: _path(cr, T3_PATH), t, 4)
    _path(cr, T3_PATH)
    tg = cairo.LinearGradient(0, 184, 0, 240)
    tg.add_color_stop_rgb(0, *_mix((.30, .30, .31), lit, t)); tg.add_color_stop_rgb(1, *_mix((.15, .15, .16), lit, t * .8))
    cr.set_source(tg); cr.fill_preserve()
    cr.set_source_rgba(0, 0, 0, .55); cr.set_line_width(2); cr.stroke()
    _text(cr, "GAMESIR", 500, 211, 19, dark_glyph if t > .5 else (.09, .10, .10), 1)

    # C1..C4 macro keys on the front.
    for label, key, x, y, angle in (MACROS if SHOW_EXTRAS else ()):
        t = held(key)
        cr.save(); cr.translate(x, y); cr.rotate(math.radians(angle))
        trace = lambda: _rr(cr, -25, -12, 50, 24, 12)
        glow(trace, t, 3); trace()
        cr.set_source_rgb(*_mix((1, .44, .26), lit, t)); cr.fill_preserve()
        cr.set_source_rgba(0, 0, 0, .35); cr.set_line_width(2); cr.stroke()
        _text(cr, label, 0, 1, 16, dark_glyph if t > .5 else (.56, .19, .11), 1)
        cr.restore()

    # D-pad: orange well, black cross, four keys.
    cr.arc(260, 307, 63, 0, 2 * math.pi)
    cr.set_source_rgb(.85, .29, .15); cr.fill_preserve()
    cr.set_source_rgba(1, .69, .49, .55); cr.set_line_width(1.2); cr.stroke()
    _path(cr, "M243 253H277V290H314V324H277V361H243V324H206V290H243Z")
    cr.set_source_rgb(.08, .08, .09); cr.fill_preserve()
    cr.set_source_rgb(.70, .28, .17); cr.set_line_width(3); cr.stroke()
    for key, shape in DPAD_KEYS.items():
        t = held(key)
        glow(lambda s=shape: _path(cr, s), t, 3)
        _path(cr, shape)
        dg = cairo.LinearGradient(208, 255, 312, 361)
        dg.add_color_stop_rgb(0, *_mix((.33, .33, .33), lit, t)); dg.add_color_stop_rgb(.45, *_mix((.15, .16, .16), lit, t))
        dg.add_color_stop_rgb(1, *_mix((.04, .05, .06), lit, t * .8))
        cr.set_source(dg); cr.fill_preserve()
        cr.set_source_rgba(0, 0, 0, .55); cr.set_line_width(1.4); cr.stroke()
        _path(cr, DPAD_MARKS[key])
        cr.set_source_rgb(*_mix((.40, .40, .40), dark_glyph, t)); cr.fill()

    # ABXY.
    for key, (x, y, letter) in FACE.items():
        t = held(key)
        halo(x, y, 24, t)
        cr.arc(x, y, 25, 0, 2 * math.pi); cr.set_source_rgb(.84, .29, .15); cr.fill_preserve()
        cr.set_source_rgba(1, .69, .51, .9); cr.set_line_width(1.2); cr.stroke()
        cr.arc(x, y, 22, 0, 2 * math.pi)
        bg = cairo.LinearGradient(x - 9, y - 22, x + 9, y + 22)
        bg.add_color_stop_rgb(0, *_mix((.33, .33, .33), lit, t)); bg.add_color_stop_rgb(.45, *_mix((.15, .16, .16), lit, t))
        bg.add_color_stop_rgb(1, *_mix((.04, .05, .06), lit, t * .8))
        cr.set_source(bg); cr.fill_preserve(); cr.set_source_rgba(0, 0, 0, .55); cr.set_line_width(1.4); cr.stroke()
        cr.arc(x, y, 18, math.radians(205), math.radians(335)); cr.set_source_rgba(1, 1, 1, .16)
        cr.set_line_width(2); cr.stroke()
        _text(cr, letter, x, y + 1, 30, _mix((.96, .96, .94), dark_glyph, t), 0)

    # View / Share / Menu.
    for key, cx, icon in SMALL:
        if key == "SHARE" and not SHOW_EXTRAS:
            continue
        real = EXTRA_KEYS["SHARE"] if key == "SHARE" else key
        t = held(real)
        halo(cx, 302, 16, t)
        cr.arc(cx, 302, 16, 0, 2 * math.pi)
        cr.set_source_rgb(*_mix((.94, .39, .24), lit, t)); cr.fill_preserve()
        cr.set_source_rgba(0, 0, 0, .35); cr.set_line_width(1.4); cr.stroke()
        cr.set_source_rgb(*_mix((.65, .24, .14), dark_glyph, t)); cr.set_line_width(1.5)
        if icon == "view":
            cr.rectangle(cx - 9, 298, 12, 9); cr.stroke(); cr.rectangle(cx - 3, 293, 12, 9); cr.stroke()
        elif icon == "share":
            cr.arc(cx, 302, 7, 0, 2 * math.pi); cr.stroke()
        else:
            for off in (-5, 0, 5):
                cr.move_to(cx - 8, 302 + off); cr.line_to(cx + 8, 302 + off)
            cr.stroke()

    # Little indicator lights.
    cr.set_source_rgb(1, .84, .53)
    for x, w in ((439, 12), (477, 12), (496, 8), (511, 12), (549, 12)):
        _rr(cr, x, 337, w, 4, 2); cr.fill()

    # Sticks: the rim is fixed, only the cap moves.
    for name, (cx, cy, button) in STICKS.items():
        sx, sy = axes.get(name, (0.0, 0.0))
        t = held(button)
        n = math.hypot(sx, sy)
        if n > 1:
            sx, sy = sx / n, sy / n
        px, py = cx + sx * 13, cy + sy * 13
        cr.arc(cx, cy, 55, 0, 2 * math.pi); cr.set_source_rgb(*_mix((.98, .48, .31), lit, t)); cr.fill_preserve()
        cr.set_source_rgb(*_mix((.80, .29, .16), lit, t)); cr.set_line_width(2); cr.stroke()
        cr.arc(cx, cy, 50, 0, 2 * math.pi); cr.set_source_rgba(.65, .70, .68, .6); cr.set_line_width(1); cr.stroke()
        cr.arc(cx, cy, 45, 0, 2 * math.pi); cr.set_source_rgb(.06, .07, .07); cr.fill()
        cr.arc(cx, cy, 42, 0, 2 * math.pi); cr.set_source_rgb(.14, .15, .15); cr.fill_preserve()
        cr.set_source_rgb(.33, .33, .33); cr.set_line_width(1); cr.stroke()
        halo(px, py, 32, max(t, min(1, n) * .25))
        cr.save(); cr.scale(1, 36 / 39); cr.arc(px, (py + 8) * 39 / 36, 39, 0, 2 * math.pi); cr.restore()
        cr.set_source_rgb(.04, .05, .06); cr.fill()
        cr.arc(px, py - 3, 39, 0, 2 * math.pi)
        cap = cairo.RadialGradient(px - 8, py - 12, 4, px, py - 3, 40)
        cap.add_color_stop_rgb(0, *_mix((.27, .27, .28), lit, t)); cap.add_color_stop_rgb(.7, *_mix((.15, .16, .16), lit, t * .8))
        cap.add_color_stop_rgb(1, *_mix((.07, .07, .08), lit, t * .6))
        cr.set_source(cap); cr.fill_preserve(); cr.set_source_rgb(.06, .07, .08); cr.set_line_width(2); cr.stroke()
        for radius, alpha in ((33, .07), (28, .12), (22, .06), (16, .05), (10, .05)):
            cr.arc(px, py - 4, radius, 0, 2 * math.pi); cr.set_source_rgba(1, 1, 1, alpha)
            cr.set_line_width(1.2); cr.stroke()

    # Home: the GameSir eagle.
    t = held("BTN_MODE")
    halo(500, 398, 26, t)
    cr.arc(500, 398, 30, 0, 2 * math.pi); cr.set_source_rgb(*_mix((.95, .46, .30), lit, t)); cr.fill_preserve()
    cr.set_source_rgb(.86, .30, .16); cr.set_line_width(2); cr.stroke()
    cr.arc(500, 398, 26, 0, 2 * math.pi); cr.set_source_rgb(*_mix((.97, .96, .94), lit, t * .8)); cr.fill()
    pixels = max(1, round(math.hypot(*cr.user_to_device_distance(46, 0)) * cr.get_target().get_device_scale()[0]))
    cr.save(); cr.translate(500 - 23, 398 - 23); cr.scale(46 / pixels, 46 / pixels)
    cr.set_source_surface(_logo_at(pixels), 0, 0); cr.paint(); cr.restore()

    # Charging port.
    cr.save(); cr.translate(500, 489); cr.scale(10, 4); cr.arc(0, 0, 1, 0, 2 * math.pi); cr.restore()
    cr.set_source_rgb(.07, .08, .09); cr.fill_preserve(); cr.set_source_rgb(.72, .24, .09); cr.set_line_width(1); cr.stroke()

    # Back paddles and the M key sit on top of the shell.
    for spec in EXTERNAL:
        external(*spec)
