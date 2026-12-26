"""Animations that follow the desktop's own preferences.

GTK and libadwaita already stop animating when the system turns animations off.
Newer versions also expose "reduced motion", which keeps fades but asks for no
movement; older ones lack the property and simply never report it.
"""
from gi.repository import Adw, Gtk

REDUCED = "gtk-interface-reduced-motion"


def reduced():
    settings = Gtk.Settings.get_default()
    if settings.find_property(REDUCED) is None:
        return False
    return int(settings.get_property(REDUCED)) != 0


def follow(widget, apply):
    """Call `apply(reduced)` now and whenever the preference changes."""
    settings = Gtk.Settings.get_default()
    apply(reduced())
    if settings.find_property(REDUCED) is not None:
        handler = settings.connect(f"notify::{REDUCED}", lambda *_: apply(reduced()))
        widget.connect("destroy", lambda *_: settings.disconnect(handler))


class Glide:
    """Moves several sliders to new values together."""

    def __init__(self, widget, guard):
        self._guard = guard      # called as guard(function): the move is not an edit
        self._moves = []
        self._animation = Adw.SpringAnimation.new(
            widget, 0, 1, Adw.SpringParams.new(1, 1, 500),
            Adw.CallbackAnimationTarget.new(self._step))

    def _step(self, progress):
        def move():
            for scale, start, end in self._moves:
                scale.set_value(start + (end - start) * progress)
        self._guard(move)

    def to(self, targets):
        """`targets` is a list of (scale, value)."""
        self._animation.pause()
        self._moves = [(s, s.get_value(), v) for s, v in targets]
        if reduced():
            self._step(1)
        else:
            self._animation.reset()
            self._animation.play()

    def yield_to(self, scale):
        """The user grabbed a slider: finish the others, leave that one."""
        if self._animation.get_state() == Adw.AnimationState.PLAYING:
            self._moves = [m for m in self._moves if m[0] is not scale]
            self._animation.skip()


class FadingLabel(Gtk.Stack):
    """A label whose text cross-fades when it changes."""

    def __init__(self, **label):
        super().__init__(transition_type=Gtk.StackTransitionType.CROSSFADE,
                         transition_duration=200, vhomogeneous=False,
                         hhomogeneous=False)
        self._labels = [Gtk.Label(**label), Gtk.Label(**label)]
        for item in self._labels:
            self.add_child(item)

    def set_label(self, text):
        shown = self.get_visible_child()
        if shown.get_label() == text:
            return
        other = self._labels[shown is self._labels[0]]
        other.set_label(text)
        self.set_visible_child(other)
