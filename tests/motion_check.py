"""Check that the window's animations obey the desktop's preferences.

    python3 tests/motion_check.py     (opens a window for a few seconds)
"""
import pathlib
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).parent.parent))
from vivobook_sound import app, engine, motion, tuning  # noqa: E402
from gi.repository import Adw, GLib, Gtk  # noqa: E402

failures = 0


class FakeLive(engine.Live):
    def find(self):
        return 1, {}, {"kind": "internal", "connection": "internal"}

    def push(self, controls):
        pass

    def send_outputs(self, outputs):
        pass


def expect(label, good, seen):
    global failures
    failures += not good
    print("ok " if good else "BAD", label, seen)


def wait(ms):
    loop = GLib.MainLoop()
    GLib.timeout_add(ms, loop.quit)
    loop.run()


def check(window, settings):
    gtk = Gtk.Settings.get_default()
    band = window.bands[0]
    high, low = window.profile_buttons["movie"], window.profile_buttons["voice"]

    def switch(button):
        """Values of the first band just after changing profile, and at rest."""
        button.set_active(True)
        seen = [band.get_value()]
        for _ in range(12):
            wait(16)
            seen.append(band.get_value())
        wait(700)
        return seen, band.get_value()

    settings.changes["movie"]["geq"] = [10.0] + [0.0] * 9
    seen, end = switch(high)
    expect("animated", any(0 < v < 10 for v in seen) and end == 10, end)
    expect("animating is not an edit", settings.changes["voice"] == {},
           settings.changes["voice"])

    gtk.props.gtk_enable_animations = False
    seen, end = switch(low)
    expect("animations off: immediate", seen[1] == 0 and end == 0, seen[:2])
    gtk.props.gtk_enable_animations = True

    if gtk.find_property(motion.REDUCED):
        gtk.set_property(motion.REDUCED, 1)
        seen, end = switch(high)
        expect("reduced motion: immediate", seen[0] == 10, seen[:2])
        revealer = window.effects["surround"].revealer
        expect("reduced motion: rows fade", revealer.get_transition_type()
               == Gtk.RevealerTransitionType.CROSSFADE, "")
        gtk.set_property(motion.REDUCED, 0)
        expect("back to normal", revealer.get_transition_type()
               == Gtk.RevealerTransitionType.SLIDE_DOWN, "")
        switch(low)

    high.set_active(True)
    wait(60)
    window.bands[1].set_value(-6)      # the user grabs another slider meanwhile
    wait(700)
    geq = settings.current()["geq"]
    expect("editing during the animation", geq[:3] == [10, -6, 0]
           and [b.get_value() for b in window.bands][:3] == [10, -6, 0], geq[:3])

    real, motion.REDUCED = motion.REDUCED, "missing-property"
    expect("older GTK without the property", motion.reduced() is False, "")
    motion.REDUCED = real


def run(application):
    engine.write_filter = lambda settings: None
    settings = engine.Settings(tuning.read(engine.TUNING_FILE),
                               pathlib.Path(tempfile.mkdtemp()) / "state.json")
    window = app.Window(application, settings, FakeLive())
    window.present()

    def go():
        try:
            check(window, settings)
        finally:
            window.close()
    GLib.timeout_add(500, go)


application = Adw.Application(application_id="test.VivobookMotion")
application.connect("activate", run)
application.run()
print("failures:", failures)
sys.exit(bool(failures))
