"""On-screen banner: shows Familiar's answer in the top left corner over the game.

Run as its own process with the system Python, which has GTK (the venv does not):
    /usr/bin/python3 banner.py "text" SECONDS [--gamescope]

Two ways to stay over a fullscreen game:

- Desktop Mode (KDE): an override-redirect window the size of the box, which
  KWin does not manage. Fullscreen games restack their own window, so it raises
  itself twice a second.
- Game Mode (--gamescope): a transparent full-screen window marked with
  GAMESCOPE_EXTERNAL_OVERLAY, the way Steam's performance overlay is drawn.
  gamescope stretches overlay windows to the full screen, so only the box in the
  corner is painted. It must never raise itself: gamescope drops it if it does.

Either way the window takes no focus and has an empty input region, so all input
goes to the game. The text and box are drawn with Pango and cairo directly.
Colors are from docs/brand.md. It only draws; it never sends input anywhere.
"""

import subprocess
import sys

import cairo
import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("Pango", "1.0")
gi.require_version("PangoCairo", "1.0")
from gi.repository import Gdk, GLib, Gtk, Pango, PangoCairo  # noqa: E402

MARGIN = 14         # gap from the screen's top left corner, in pixels
WIDTH_SHARE = 0.40  # box width as a share of the screen width
PAD_X, PAD_Y = 18, 12
RADIUS = 12
FONT = "Inter, Sans 13"
MAX_VERDICT_WORDS = 4

NIGHT = (0x15 / 255, 0x17 / 255, 0x1A / 255, 0.90)
BONE = "#E6E1D6"
EYE_GREEN = "#7BE08A"
EAR_GREY = (0x4A / 255, 0x4E / 255, 0x55 / 255, 1.0)


def split_verdict(text: str) -> tuple[str, str]:
    """('Keep it.', 'More Fury regen...') when the first sentence is a short verdict."""
    text = text.strip()
    end = text.find(".")
    if end == -1:
        return "", text
    first, rest = text[: end + 1], text[end + 1 :].strip()
    if len(first.split()) > MAX_VERDICT_WORDS:
        return "", text
    return first, rest


def markup(text: str) -> str:
    verdict, rest = split_verdict(text)
    esc = GLib.markup_escape_text
    if not verdict:
        return f'<span foreground="{BONE}">{esc(text)}</span>'
    return (f'<span foreground="{EYE_GREEN}" weight="bold">{esc(verdict)}</span>'
            f'<span foreground="{BONE}"> {esc(rest)}</span>')


class Banner(Gtk.Window):
    def __init__(self, text: str, gamescope: bool):
        self.gamescope = gamescope
        super().__init__(type=Gtk.WindowType.TOPLEVEL if gamescope else Gtk.WindowType.POPUP)
        self.set_decorated(False)
        self.set_accept_focus(False)
        self.set_focus_on_map(False)
        self.set_app_paintable(True)
        visual = self.get_screen().get_rgba_visual()
        if visual:
            self.set_visual(visual)

        geo = Gdk.Display.get_default().get_monitor(0).get_geometry()
        self.text_width = int(geo.width * WIDTH_SHARE) - 2 * PAD_X
        self.markup = markup(text)
        box_w, box_h = self.box_size()

        self.connect("draw", self.on_draw)
        self.connect("realize", self.on_realize)
        if gamescope:
            self.set_default_size(geo.width, geo.height)
            self.move(geo.x, geo.y)
        else:
            self.set_default_size(box_w, box_h)
            self.move(geo.x + MARGIN, geo.y + MARGIN)
        self.show_all()

    def layout(self, context) -> Pango.Layout:
        layout = PangoCairo.create_layout(context)
        layout.set_font_description(Pango.FontDescription.from_string(FONT))
        layout.set_width(self.text_width * Pango.SCALE)
        layout.set_wrap(Pango.WrapMode.WORD)
        layout.set_markup(self.markup, -1)
        return layout

    def box_size(self) -> tuple[int, int]:
        surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, 1, 1)
        _, logical = self.layout(cairo.Context(surface)).get_pixel_extents()
        return logical.width + 2 * PAD_X, logical.height + 2 * PAD_Y

    def on_realize(self, _w):
        self.input_shape_combine_region(cairo.Region())  # click-through
        if self.gamescope:
            gi.require_version("GdkX11", "3.0")
            from gi.repository import GdkX11  # noqa: F401

            xid = self.get_window().get_xid()
            subprocess.run(["xprop", "-id", str(xid), "-f", "GAMESCOPE_EXTERNAL_OVERLAY",
                            "32c", "-set", "GAMESCOPE_EXTERNAL_OVERLAY", "1"], check=False)

    def on_draw(self, _w, cr):
        cr.set_operator(cairo.OPERATOR_SOURCE)
        cr.set_source_rgba(0, 0, 0, 0)
        cr.paint()
        cr.set_operator(cairo.OPERATOR_OVER)
        if self.gamescope:
            cr.translate(MARGIN, MARGIN)  # the window is the whole screen
        layout = self.layout(cr)
        _, logical = layout.get_pixel_extents()
        w, h = logical.width + 2 * PAD_X, logical.height + 2 * PAD_Y
        r = RADIUS
        cr.new_sub_path()
        cr.arc(w - r, r, r, -1.5708, 0)
        cr.arc(w - r, h - r, r, 0, 1.5708)
        cr.arc(r, h - r, r, 1.5708, 3.1416)
        cr.arc(r, r, r, 3.1416, 4.7124)
        cr.close_path()
        cr.set_source_rgba(*NIGHT)
        cr.fill_preserve()
        cr.set_source_rgba(*EAR_GREY)
        cr.set_line_width(1.5)
        cr.stroke()
        cr.move_to(PAD_X - logical.x, PAD_Y - logical.y)
        PangoCairo.show_layout(cr, layout)
        return False

    def stay_on_top(self) -> bool:
        window = self.get_window()
        if window:
            window.raise_()
        return True


def main() -> int:
    args = [a for a in sys.argv[1:] if a != "--gamescope"]
    gamescope = "--gamescope" in sys.argv
    text = args[0] if args else "Keep it. Familiar banner test."
    seconds = float(args[1]) if len(args) > 1 else 10
    banner = Banner(text, gamescope)
    if not gamescope:
        GLib.timeout_add(500, banner.stay_on_top)  # KDE only; gamescope drops raised overlays
    GLib.timeout_add(int(seconds * 1000), Gtk.main_quit)
    Gtk.main()
    return 0


if __name__ == "__main__":
    sys.exit(main())
