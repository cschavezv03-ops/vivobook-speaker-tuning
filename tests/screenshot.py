"""Render the window to PNG files without touching the real audio or settings.

    python3 tests/screenshot.py OUTPUT_DIR
"""
import pathlib
import sys
import tempfile

ROOT = pathlib.Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))
from vivobook_sound import app, engine, tuning  # noqa: E402
from gi.repository import Adw, GLib, Graphene, Gtk  # noqa: E402

OUT = pathlib.Path(sys.argv[1])


class FakeLive(engine.Live):
    output = {"kind": "internal", "connection": "internal"}

    def find(self):
        return 1, {}, self.output

    def push(self, controls):
        pass

    def send_outputs(self, outputs):
        pass


def shoot(window, name):
    widget = window.get_content()
    w, h = widget.get_width(), widget.get_height()
    snap = Gtk.Snapshot()
    Gtk.WidgetPaintable.new(window).snapshot(snap, w, h)
    texture = window.get_renderer().render_texture(
        snap.to_node(), Graphene.Rect().init(0, 0, w, h))
    texture.save_to_png(str(OUT / f"{name}.png"))
    print(name, w, h)


def run(application):
    app_css = app.Gtk.CssProvider()
    app_css.load_from_string(app.CSS)
    Gtk.StyleContext.add_provider_for_display(
        app.Gdk.Display.get_default(), app_css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    engine.write_filter = lambda settings: None
    state = pathlib.Path(tempfile.mkdtemp()) / "state.json"
    settings = engine.Settings(tuning.read(engine.TUNING_FILE), state)
    live = FakeLive()
    window = app.Window(application, settings, live)
    window.set_default_size(820, 900)
    window.present()
    manager = Adw.StyleManager.get_default()

    def movie():
        window.profile_buttons["movie"].set_active(True)
        for scale, value in zip(window.bands, (4, 3, 1, 0, -2, 0, 2, 3, 2, 1)):
            scale.set_value(value)
        manager.set_color_scheme(Adw.ColorScheme.FORCE_LIGHT)

    def scrolled():
        adjustment = window.toasts.get_child().get_vadjustment()
        adjustment.set_value(adjustment.get_upper())

    def dark():
        manager.set_color_scheme(Adw.ColorScheme.FORCE_DARK)
        live.output = {"key": "buds", "kind": "headphones", "auto": "headphones",
                       "connection": "bluetooth", "optional": True,
                       "name": "Galaxy Buds Live"}
        window.refresh()

    def off():
        window.master.set_active(False)
        window.filter_missing()

    def narrow():
        window.master.set_active(True)
        window.set_default_size(420, 900)
        window.banner.set_revealed(False)
        window.toasts.get_child().get_vadjustment().set_value(0)

    steps = [(movie, "movie-light"), (scrolled, "effects-light"), (dark, "headphones-dark"), (off, "off"),
             (narrow, "narrow"), (scrolled, "narrow-effects")]

    def play():
        if not steps:
            window.close()
            return False
        action, name = steps.pop(0)
        action()
        GLib.timeout_add(900, lambda: (shoot(window, name), play()) and False)
        return False
    GLib.timeout_add(600, play)


application = Adw.Application(application_id="test.VivobookSound")
application.connect("activate", run)
application.run()
