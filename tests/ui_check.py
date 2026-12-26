"""Check the window under different desktop configurations.

Combines languages, text sizes, window widths and an unknown icon theme, and looks
for cut texts, content wider than the window and missing icons.

    python3 tests/ui_check.py [PNG_DIR]     (opens windows for a few seconds)
"""
import itertools
import os
import pathlib
import subprocess
import sys
import tempfile

LANGUAGES = ("en", "es", "pt", "fr", "de")
SCALES = (1.0, 1.5)
WIDTHS = (820, 600, 360)


def child(language, scale, out):
    sys.path.insert(0, str(pathlib.Path(__file__).parent.parent))
    from vivobook_sound import app, engine, i18n, tuning
    from gi.repository import Adw, GLib, Graphene, Gtk

    class FakeLive(engine.Live):
        def find(self):
            return 1, {}, {"key": "x", "kind": "headphones", "auto": "headphones",
                           "connection": "bluetooth", "optional": True,
                           "name": "Galaxy Buds Live (0CC4)"}

        def push(self, controls):
            pass

        def send_outputs(self, outputs):
            pass

    def inside(widget):
        yield widget
        item = widget.get_first_child()
        while item:
            yield from inside(item)
            item = item.get_next_sibling()

    def look(window, width):
        problems = []
        page = window.toasts.get_child()
        needs = page.get_child().measure(Gtk.Orientation.HORIZONTAL, -1)[0]
        if needs > window.get_width():
            problems.append(f"needs {needs} px")
            problems += [f"{type(w).__name__}={w.measure(0, -1)[0]}" for w in inside(page)
                         if w.measure(0, -1)[0] > window.get_width() - 40]
        theme = Gtk.IconTheme.get_for_display(window.get_display())
        for item in inside(window):
            if not item.get_mapped():
                continue
            title = item.get_ancestor(Adw.HeaderBar)    # may shorten; it is the app name
            if isinstance(item, Gtk.Label) and not title and item.get_layout().is_ellipsized():
                problems.append(f"cut: {item.get_label()}")
            if isinstance(item, Gtk.Image) and item.get_icon_name() \
                    and not theme.has_icon(item.get_icon_name()):
                problems.append(f"no icon: {item.get_icon_name()}")
        print("BAD" if problems else "ok ", language, scale,
              f"{window.get_width()}/{width}", *problems, flush=True)
        if out:
            snap = Gtk.Snapshot()
            size = window.get_width(), window.get_height()
            Gtk.WidgetPaintable.new(window).snapshot(snap, *size)
            window.get_renderer().render_texture(
                snap.to_node(), Graphene.Rect().init(0, 0, *size)).save_to_png(
                    f"{out}/{language}-{scale}-{width}.png")

    def run(application):
        settings = Gtk.Settings.get_default()
        settings.props.gtk_xft_dpi = int(96 * 1024 * scale)
        settings.props.gtk_icon_theme_name = "theme-that-does-not-exist"
        assert i18n.language == language, i18n.language
        engine.write_filter = lambda settings: None
        app.load_css()
        app.load_icons()
        state = pathlib.Path(tempfile.mkdtemp()) / "state.json"
        window = app.Window(application, engine.Settings(
            tuning.read(engine.TUNING_FILE), state), FakeLive())
        window.profile_buttons["movie"].set_active(True)
        window.present()
        widths = list(WIDTHS)

        def step():
            if not widths:
                window.close()
                return False
            width = widths.pop(0)
            window.set_default_size(width, 900)
            GLib.timeout_add(700, lambda: (look(window, width), step()) and False)
            return False
        GLib.timeout_add(300, step)

    application = Adw.Application(application_id=f"test.Ui{language}{int(scale * 10)}")
    application.connect("activate", run)
    application.run()


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else ""
    bad = 0
    for scale in SCALES:
        running = [subprocess.Popen(
            [sys.executable, __file__, "--child", language, str(scale), out],
            env={**os.environ, "LANGUAGE": language}, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, text=True) for language in LANGUAGES]
        for process in running:
            text = process.communicate(timeout=20)[0]
            print(text, end="")
            bad += (text.count("ok ") != len(WIDTHS) or "BAD" in text
                    or "WARNING" in text or "CRITICAL" in text)
    print("failures:", bad)
    return bool(bad)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--child"]:
        child(sys.argv[2], float(sys.argv[3]), sys.argv[4])
    else:
        sys.exit(main())
