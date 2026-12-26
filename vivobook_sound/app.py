"""Vivobook Sound: the graphical control panel."""
import concurrent.futures
import pathlib
import sys
import tempfile

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402

from . import APP_ID, VERSION, engine, motion, surround_test, tuning  # noqa: E402
from .i18n import _, decimal  # noqa: E402

PROFILES = {
    "dynamic": (_("Dynamic"), "starred-symbolic",
                _("For everyday use: clear voices and a wide sound.")),
    "movie": (_("Movie"), "camera-video-symbolic",
              _("Surround, clear dialogue and an even volume between scenes.")),
    "music": (_("Music"), "folder-music-symbolic",
              _("True to the original mix, without spatial effects.")),
    "game": (_("Game"), "applications-games-symbolic",
             _("Surround to locate sounds, leaving voices untouched.")),
    "voice": (_("Voice"), "audio-input-microphone-symbolic",
              _("Calls, lessons and podcasts: words come first.")),
    "custom": (_("Custom"), "preferences-other-symbolic",
               _("Your own combination, from a neutral starting point.")),
}
IEQ = {
    "off": (_("Off"), _("No automatic tone adjustment.")),
    "detailed": (_("Detailed"), _("More presence and brightness.")),
    "balanced": (_("Balanced"), _("Bass, voices and treble in balance.")),
    "warm": (_("Warm"), _("More body and softer treble.")),
}
EFFECTS = {
    "surround": (_("Surround sound"),
                 _("Widens the scene and places the channels of 5.1 and 7.1 movies")),
    "dialog": (_("Dialogue boost"), _("Brings voices out over music and effects")),
    "leveler": (_("Even volume"),
                _("Reduces volume jumps between contents and scenes")),
}
KINDS = {
    "headphones": _("Headphones"),
    "external": _("External speakers"),
    "off": _("Unchanged"),
}
CONNECTIONS = {
    "internal": ("audio-speakers-symbolic", ""),
    "wired": ("audio-headphones-symbolic", ""),
    "bluetooth": ("audio-headphones-symbolic", " · Bluetooth"),
    "usb": ("audio-headset-symbolic", " · USB"),
    "hdmi": ("video-display-symbolic", " · HDMI"),
    "other": ("audio-card-symbolic", ""),
}
# Colours, sizes and timing come from libadwaita, so that the window follows the
# theme, accent, contrast and text size of each desktop.
CSS = """
.profile { padding: 14px 6px; border-radius: 14px; }
.profile:checked { background-color: var(--accent-bg-color); color: var(--accent-fg-color); }
.profile image { -gtk-icon-size: 24px; }
.output-icon { -gtk-icon-size: 28px; padding: 12px; border-radius: 99px;
  background-color: color-mix(in srgb, var(--accent-bg-color) 18%, transparent);
  color: var(--accent-color); }
.output-icon.off { background-color: color-mix(in srgb, currentColor 8%, transparent);
  color: inherit; opacity: var(--dim-opacity, .55); }
.output-icon, .fades { transition: background-color 200ms, color 200ms, opacity 200ms; }
.plain-list { background: none; }
.band-value { font-size: .75em; font-weight: 600; }
.band-freq { font-size: .75em; }
"""


def load_css():
    css = Gtk.CssProvider()
    css.load_from_string(CSS)
    Gtk.StyleContext.add_provider_for_display(
        Gdk.Display.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)


def load_icons():
    """Fall back to Adwaita, which GTK installs, for icons the user's theme lacks."""
    theme = Gtk.IconTheme.get_for_display(Gdk.Display.get_default())
    for base in GLib.get_system_data_dirs():
        for folder in sorted(pathlib.Path(base, "icons/Adwaita/symbolic").glob("*/")):
            theme.add_search_path(str(folder))


def hz(freq):
    if freq < 1000:
        return str(freq)
    return decimal(f"{freq / 1000:.1f}".rstrip("0").rstrip(".")) + "k"


def no_scroll(scale):
    """Scrolling the page must not change the sliders under the pointer."""
    for controller in list(scale.observe_controllers()):
        if isinstance(controller, Gtk.EventControllerScroll):
            scale.remove_controller(controller)


def name_for(widget, text):
    widget.update_property([Gtk.AccessibleProperty.LABEL], [text])


class EffectRow(Adw.PreferencesRow):
    """A switch with an intensity slider that appears while it is on."""

    def __init__(self, title, subtitle, changed, extra=None):
        super().__init__(activatable=False, title=title)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        head = Adw.ActionRow(title=title, subtitle=subtitle, selectable=False)
        self.switch = Gtk.Switch(valign=Gtk.Align.CENTER)
        head.add_suffix(self.switch)
        head.set_activatable_widget(self.switch)
        # A row only reacts to clicks inside a list.
        rows = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE,
                           css_classes=["plain-list"])
        rows.append(head)
        box.append(rows)

        self.scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0.1, 1, 0.05)
        self.scale.set_hexpand(True)
        no_scroll(self.scale)
        name_for(self.scale, _("Intensity: {name}").format(name=title))
        line = Gtk.Box(spacing=8, margin_start=12, margin_end=12, margin_bottom=10)
        self.hints = [Gtk.Label(label=text, css_classes=["dim-label", "caption"])
                      for text in (_("Subtle"), _("Intense"))]
        for widget in (self.hints[0], self.scale, self.hints[1]):
            line.append(widget)
        if extra:
            line.append(extra)
        self.revealer = Gtk.Revealer(child=line)
        box.append(self.revealer)
        self.set_child(box)

        self.switch.bind_property("active", self.revealer, "reveal-child")
        self.switch.connect("notify::active", lambda *_args: changed(
            "on", self.switch.get_active()))
        self.scale.connect("value-changed", lambda s: changed(
            "amount", round(s.get_value(), 2)))


class Window(Adw.ApplicationWindow):
    def __init__(self, app, settings, live):
        super().__init__(application=app, title="Vivobook Sound",
                         default_width=820, default_height=860,
                         width_request=360, height_request=294)
        self.settings, self.live = settings, live
        self.loading = False       # widgets are being filled, not edited
        self.glide = motion.Glide(self, self.quietly)
        self.output = {}
        self.output_choices = [None, *KINDS]
        self.push_id = self.save_id = self.refresh_id = self.test_id = 0
        self.node = None
        self.watcher = None
        self.worker = concurrent.futures.ThreadPoolExecutor(1)

        self.toasts = Adw.ToastOverlay()
        self.banner = Adw.Banner(title=_("The sound processor is stopped"),
                                 button_label=_("Start"))
        self.banner.connect("button-clicked", self.restart_filter)
        view = Adw.ToolbarView(content=self.toasts)
        view.add_top_bar(self.header())
        view.add_top_bar(self.banner)
        self.set_content(view)

        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=24,
                       margin_top=12, margin_bottom=32, margin_start=12, margin_end=12)
        page.append(self.output_card())
        self.controls = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=24)
        for part in (self.profile_section(), self.equalizer_section(),
                     self.effects_section(), self.listening_section()):
            self.controls.append(part)
        page.append(self.controls)
        self.toasts.set_child(Gtk.ScrolledWindow(
            child=Adw.Clamp(maximum_size=780, tightening_threshold=780, child=page)))
        for limit, flow_columns, vertical in ((720, 3, False), (500, 3, True), (300, 2, True)):
            point = Adw.Breakpoint.new(
                Adw.BreakpointCondition.parse(f"max-width: {limit}sp"))
            point.add_setter(self.flow, "max-children-per-line", flow_columns)
            if vertical:
                point.add_setter(self.ieq, "orientation", Gtk.Orientation.VERTICAL)
                point.add_setter(self.kind, "use-subtitle", True)
            if limit == 300:
                point.add_setter(self.profile_foot, "orientation",
                                 Gtk.Orientation.VERTICAL)
                for hint in (h for row in self.effects.values() for h in row.hints):
                    point.add_setter(hint, "visible", False)
            self.add_breakpoint(point)

        self.monitor = Gio.File.new_for_path(str(settings.path)).monitor_file(
            Gio.FileMonitorFlags.NONE)
        self.monitor.connect("changed", self.state_file_changed)
        self.connect("close-request", self.closing)
        motion.follow(self, self.motion_changed)
        self.fill(animate=False)
        self.show_output()
        self.watch_audio()
        self.background(lambda outputs=dict(settings.general["outputs"]):
                        self.live.send_outputs(outputs), None)
        self.refresh()

    # -- layout -------------------------------------------------------------
    def header(self):
        bar = Adw.HeaderBar()
        menu = Gio.Menu()
        menu.append(_("About Vivobook Sound"), "app.about")
        button = Gtk.MenuButton(icon_name="open-menu-symbolic", menu_model=menu,
                                primary=True, tooltip_text=_("Main menu"))
        bar.pack_end(button)
        return bar

    def output_card(self):
        self.output_icon = Gtk.Image(css_classes=["output-icon"], valign=Gtk.Align.CENTER)
        self.output_name = motion.FadingLabel(
            xalign=0, css_classes=["title-3"], wrap=True)
        self.output_state = motion.FadingLabel(
            xalign=0, css_classes=["dim-label"], wrap=True)
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True,
                       valign=Gtk.Align.CENTER)
        text.append(self.output_name)
        text.append(self.output_state)
        self.master = Gtk.Switch(valign=Gtk.Align.CENTER,
                                 tooltip_text=_("Switch between enhanced and original"))
        name_for(self.master, _("Enhanced sound"))
        self.master.connect("notify::active", self.general_changed, "enabled")
        card = Gtk.Box(spacing=16, css_classes=["card"])
        inner = Gtk.Box(spacing=16, margin_top=16, margin_bottom=16, margin_start=16,
                        margin_end=16, hexpand=True)
        for widget in (self.output_icon, text, self.master):
            inner.append(widget)
        card.append(inner)
        return card

    def profile_section(self):
        flow = self.flow = Gtk.FlowBox(
            selection_mode=Gtk.SelectionMode.NONE, homogeneous=True,
            min_children_per_line=2, max_children_per_line=6,
            column_spacing=4, row_spacing=4)
        self.profile_buttons = {}
        first = None
        for key, (name, icon, _text) in PROFILES.items():
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            box.append(Gtk.Image(icon_name=icon))
            box.append(Gtk.Label(label=name))
            button = Gtk.ToggleButton(child=box, group=first,
                                      css_classes=["card", "activatable", "profile"])
            first = first or button
            name_for(button, name)
            button.connect("toggled", self.profile_chosen, key)
            self.profile_buttons[key] = button
            flow.append(button)
            button.get_parent().set_focusable(False)
        self.profile_text = motion.FadingLabel(xalign=0, wrap=True, hexpand=True,
                                               css_classes=["dim-label"])
        self.reset_button = Gtk.Button(label=_("Reset profile"),
                                       css_classes=["flat", "fades"],
                                       valign=Gtk.Align.CENTER)
        self.reset_button.connect("clicked", self.reset_profile)
        # Keeps its space while hidden, so nothing jumps while editing.
        foot = self.profile_foot = Gtk.Box(spacing=8)
        foot.append(self.profile_text)
        foot.append(self.reset_button)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.append(Gtk.Label(label=_("Profile"), xalign=0, css_classes=["heading"]))
        box.append(flow)
        box.append(foot)
        return box

    def equalizer_section(self):
        group = Adw.PreferencesGroup(title=_("Equalizer"))
        smart = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8,
                        margin_top=12, margin_bottom=12, margin_start=12, margin_end=12)
        smart.append(Gtk.Label(label=_("Smart equalizer"), xalign=0, wrap=True))
        self.ieq = Adw.ToggleGroup(homogeneous=True, hexpand=True)
        for key, (name, _text) in IEQ.items():
            self.ieq.add(Adw.Toggle(name=key, label=name))
        self.ieq.connect("notify::active-name", self.ieq_changed)
        name_for(self.ieq, _("Smart equalizer"))
        smart.append(self.ieq)
        self.ieq_text = motion.FadingLabel(xalign=0, wrap=True,
                                           css_classes=["dim-label", "caption"])
        smart.append(self.ieq_text)
        group.add(Adw.PreferencesRow(activatable=False, child=smart))

        manual = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin_top=12,
                         margin_bottom=12, margin_start=12, margin_end=12)
        head = Gtk.Box()
        head.append(Gtk.Label(label=_("Your equalization"), xalign=0, hexpand=True,
                              wrap=True))
        self.flat_button = Gtk.Button(label=_("Set to zero"), css_classes=["flat"])
        self.flat_button.connect("clicked", lambda *_args: self.geq_flat())
        head.append(self.flat_button)
        manual.append(head)
        bands = Gtk.Box(homogeneous=True)
        self.bands, self.band_values = [], []
        for i, freq in enumerate(engine.GEQ_FREQ):
            value = Gtk.Label(css_classes=["band-value", "numeric"])
            scale = Gtk.Scale.new_with_range(Gtk.Orientation.VERTICAL,
                                             -engine.GEQ_RANGE, engine.GEQ_RANGE, 1)
            scale.set_inverted(True)
            scale.set_has_origin(False)
            scale.set_size_request(-1, 170)
            scale.set_halign(Gtk.Align.CENTER)
            no_scroll(scale)
            name_for(scale, _("{frequency} hertz, in decibels").format(
                frequency=freq))
            scale.connect("value-changed", self.band_changed, i)
            column = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            # The range is symmetric, so 0 dB sits exactly half way.
            slider = Gtk.Overlay(child=Gtk.Separator(valign=Gtk.Align.CENTER))
            slider.add_overlay(scale)
            slider.set_measure_overlay(scale, True)
            for widget in (value, slider, Gtk.Label(
                    label=hz(freq), css_classes=["band-freq", "dim-label"])):
                column.append(widget)
            bands.append(column)
            self.bands.append(scale)
            self.band_values.append(value)
        # Large text on a narrow window: scroll the bands, not the whole page.
        manual.append(Gtk.ScrolledWindow(vscrollbar_policy=Gtk.PolicyType.NEVER,
                                         child=bands))
        manual.append(Gtk.Label(label=_("Bass  ←  frequency (Hz)  →  Treble"), wrap=True,
                                justify=Gtk.Justification.CENTER,
                                css_classes=["dim-label", "caption"]))
        group.add(Adw.PreferencesRow(activatable=False, child=manual))
        return group

    def effects_section(self):
        group = Adw.PreferencesGroup(title=_("Effects"))
        self.test_button = Gtk.Button(label=_("Test"), valign=Gtk.Align.CENTER,
                                      tooltip_text=_("Plays sounds around you"))
        self.test_button.connect("clicked", self.play_test)
        self.effects = {}
        for key, (title, subtitle) in EFFECTS.items():
            row = EffectRow(title, subtitle,
                            lambda part, value, key=key: self.setting_changed(
                                key if part == "on" else f"{key}_amount", value),
                            self.test_button if key == "surround" else None)
            self.effects[key] = row
            group.add(row)
        return group

    def listening_section(self):
        group = Adw.PreferencesGroup(title=_("Listening"),
                                     description=_("Applies to every profile"))
        self.kind = Adw.ComboRow(title=_("Output type"))
        self.kind.connect("notify::selected", self.kind_changed)
        self.kind.connect("notify::use-subtitle", lambda *_args: self.show_output())
        self.loudness = Adw.SwitchRow(
            title=_("Compensate at low volume"),
            subtitle=_("Restores the bass the ear loses when the volume is low"))
        self.loudness.connect("notify::active", self.general_changed, "loudness")
        group.add(self.kind)
        group.add(self.loudness)
        return group

    # -- settings to widgets --------------------------------------------------
    def quietly(self, action):
        """Change widgets without taking it for an edit by the user."""
        before, self.loading = self.loading, True
        try:
            action()
        finally:
            self.loading = before

    def motion_changed(self, reduced):
        for row in self.effects.values():
            row.revealer.set_transition_type(
                Gtk.RevealerTransitionType.CROSSFADE if reduced
                else Gtk.RevealerTransitionType.SLIDE_DOWN)

    def fill(self, animate=True):
        self.quietly(self.fill_switches)
        now = self.settings.current()
        targets = [*zip(self.bands, now["geq"]),
                   *((row.scale, now[f"{key}_amount"])
                     for key, row in self.effects.items())]
        if animate:
            self.glide.to(targets)
        else:
            self.quietly(lambda: [s.set_value(v) for s, v in targets])
        self.describe()

    def fill_switches(self):
        general, now = self.settings.general, self.settings.current()
        self.master.set_active(general["enabled"])
        self.loudness.set_active(general["loudness"])
        self.profile_buttons[self.settings.profile].set_active(True)
        self.ieq.set_active_name(now["ieq"])
        for key, row in self.effects.items():
            row.switch.set_active(now[key])

    def describe(self):
        """Refresh the texts that depend on the settings."""
        general, now = self.settings.general, self.settings.current()
        self.controls.set_sensitive(general["enabled"])
        self.profile_text.set_label(PROFILES[self.settings.profile][2])
        self.ieq_text.set_label(IEQ[now["ieq"]][1])
        modified = self.settings.modified()
        self.reset_button.set_opacity(1 if modified else 0)
        self.reset_button.set_sensitive(modified)
        self.flat_button.set_sensitive(any(now["geq"]))
        for label, value in zip(self.band_values, now["geq"]):
            label.set_label(f"{value:+.0f}".replace("-", "−") if value else "0")

    # -- widgets to settings --------------------------------------------------
    def changed(self):
        self.describe()
        self.show_output()
        if not self.push_id:
            self.push_id = GLib.timeout_add(40, self.push)
        if self.save_id:
            GLib.source_remove(self.save_id)
        self.save_id = GLib.timeout_add(400, self.save)

    def setting_changed(self, key, value):
        if not self.loading:
            if key.endswith("_amount"):
                self.glide.yield_to(self.effects[key.removesuffix("_amount")].scale)
            self.settings.set(key, value)
            self.changed()

    def general_changed(self, widget, _param, key):
        if not self.loading:
            self.settings.general[key] = widget.get_active()
            self.changed()

    def profile_chosen(self, button, key):
        if button.get_active() and not self.loading:
            self.settings.general["profile"] = key
            self.fill()
            self.changed()

    def kind_changed(self, *_args):
        index = self.kind.get_selected()
        if self.loading or not self.output.get("optional") or index >= len(
                self.output_choices):
            return
        outputs = self.settings.general["outputs"]
        chosen = self.output_choices[index]
        if chosen:
            outputs[self.output["key"]] = chosen
        else:
            outputs.pop(self.output["key"], None)
        copy = dict(outputs)
        self.background(lambda: self.live.send_outputs(copy), None)
        self.refresh_soon()
        self.changed()

    def ieq_changed(self, *_args):
        self.setting_changed("ieq", self.ieq.get_active_name())

    def band_changed(self, scale, index):
        if self.loading:
            return
        self.glide.yield_to(scale)
        value = float(round(scale.get_value()))
        geq = self.settings.current()["geq"]
        if geq[index] != value:
            geq[index] = value
            self.setting_changed("geq", geq)

    def geq_flat(self):
        self.settings.set("geq", [0.0] * len(self.bands))
        self.fill()
        self.changed()

    def reset_profile(self, *_args):
        profile, before = self.settings.profile, self.settings.changes[
            self.settings.profile]
        self.settings.reset()
        self.fill()
        self.changed()
        toast = Adw.Toast(title=_("{profile} profile reset").format(
            profile=PROFILES[profile][0]), button_label=_("Undo"))

        def undo(*_args):
            self.settings.changes[profile] = before
            self.fill()
            self.changed()
        toast.connect("button-clicked", undo)
        self.toasts.add_toast(toast)

    # -- applying -------------------------------------------------------------
    def push(self):
        self.push_id = 0
        controls = self.settings.controls()
        self.background(lambda: self.live.push(controls), None)
        return GLib.SOURCE_REMOVE

    def save(self):
        self.save_id = 0
        try:
            self.settings.save()
            engine.write_filter(self.settings)
        except OSError as err:
            self.toasts.add_toast(Adw.Toast(
                title=_("Could not save: {reason}").format(reason=err.strerror)))
        return GLib.SOURCE_REMOVE

    def background(self, work, done):
        """Run in order, off the interface thread."""
        def finished(future):
            error = future.exception()
            if isinstance(error, engine.EngineError):
                GLib.idle_add(self.filter_missing)
            elif error:
                GLib.idle_add(sys.excepthook, type(error), error, error.__traceback__)
            elif done:
                GLib.idle_add(done, future.result())
        self.worker.submit(work).add_done_callback(finished)

    def state_file_changed(self, *_args):
        """Another program (the terminal command) changed the settings."""
        if self.save_id:
            return
        other = engine.Settings(self.settings.tuned, self.settings.path)
        if (other.general, other.changes) != (self.settings.general,
                                              self.settings.changes):
            self.settings = other
            self.fill()
            self.show_output()
            # The terminal command already sent these values.
            self.background(self.live.forget, None)

    # -- what is playing --------------------------------------------------------
    def watch_audio(self):
        try:
            self.watcher = Gio.Subprocess.new(
                ["pactl", "subscribe"], Gio.SubprocessFlags.STDOUT_PIPE
                | Gio.SubprocessFlags.STDERR_SILENCE)
        except GLib.Error:
            return
        lines = Gio.DataInputStream.new(self.watcher.get_stdout_pipe())

        def read(stream, result):
            try:
                line = stream.read_line_finish_utf8(result)[0]
            except GLib.Error:
                return
            if line is None:
                return
            if any(word in line for word in (" sink #", " card #", " server")):
                self.refresh_soon()
            stream.read_line_async(GLib.PRIORITY_DEFAULT, None, read)
        lines.read_line_async(GLib.PRIORITY_DEFAULT, None, read)

    def refresh_soon(self):
        if not self.refresh_id:
            self.refresh_id = GLib.timeout_add(300, self.refresh)

    def refresh(self):
        self.refresh_id = 0
        self.background(self.live.find, self.refreshed)
        return GLib.SOURCE_REMOVE

    def refreshed(self, result):
        node, _, output = result
        self.banner.set_revealed(False)
        if self.node not in (None, node):   # the filter was restarted
            self.background(self.live.forget, None)
            self.push()
        self.node = node
        self.output = output or {}
        self.show_output()

    def show_output(self):
        out = self.output
        connection, kind = out.get("connection", "internal"), out.get("kind", "internal")
        optional = out.get("optional", False)
        icon, suffix = CONNECTIONS[connection]
        if kind == "external" and connection != "hdmi":
            icon = "audio-speakers-symbolic"
        name = {"internal": _("Laptop speakers"),
                "wired": _("Wired headphones")}.get(connection) or out.get("name")

        active = self.settings.general["enabled"] and kind != "off"
        if not self.settings.general["enabled"]:
            text = _("Original sound")
        elif active:
            text = f"{_('Enhanced sound')} · {PROFILES[self.settings.profile][0]}"
        elif optional:
            text = _("Unchanged on this output")
        elif connection == "bluetooth":
            text = _("In a call: unchanged")
        else:
            text = _("Multichannel sound: sent unchanged")
        self.output_icon.set_from_icon_name(icon)
        self.output_name.set_label(name)
        self.output_state.set_label(text + suffix)
        (self.output_icon.remove_css_class if active
         else self.output_icon.add_css_class)("off")
        self.quietly(lambda: self.show_kind(name, optional))

    def show_kind(self, name, optional):
        """Offer the kinds for the current output, or explain why not."""
        self.kind.set_sensitive(optional)
        auto = self.output.get("auto")
        labels, chosen = [_("Automatic")], None
        if optional:
            labels += KINDS.values()
            chosen = self.settings.general["outputs"].get(self.output["key"])
        if chosen:
            text = _("How to treat “{device}”").format(device=name)
        elif optional:
            text = _("Recognized as: {kind}").format(kind=KINDS[auto])
        else:
            text = _("Recognized on its own")
        if not self.kind.get_use_subtitle():    # when narrow, it shows the choice
            self.kind.set_subtitle(GLib.markup_escape_text(text))
        model = self.kind.get_model()
        if model is None or [i.get_string() for i in model] != labels:
            self.kind.set_model(Gtk.StringList.new(labels))
        self.kind.set_selected(self.output_choices.index(chosen))

    def filter_missing(self):
        self.live.forget()
        self.banner.set_revealed(True)

    def restart_filter(self, *_args):
        self.save()
        try:
            Gio.Subprocess.new(["systemctl", "--user", "restart",
                                "filter-chain.service"], Gio.SubprocessFlags.NONE)
        except GLib.Error as err:
            self.toasts.add_toast(Adw.Toast(title=err.message))
            return
        GLib.timeout_add(1500, self.refresh)

    # -- surround test ------------------------------------------------------------
    def play_test(self, *_args):
        folder = tempfile.TemporaryDirectory()
        path = pathlib.Path(folder.name) / "test.wav"
        surround_test.write(path)
        try:
            player = Gio.Subprocess.new(["pw-play", str(path)], Gio.SubprocessFlags.NONE)
        except GLib.Error as err:
            folder.cleanup()
            self.toasts.add_toast(Adw.Toast(title=err.message))
            return
        self.test_button.set_sensitive(False)
        names = iter([name for name, _channel in surround_test.POSITIONS])

        def step():
            name = next(names, None)
            if name is None:
                self.test_id = 0
                return GLib.SOURCE_REMOVE
            self.test_button.set_label(_(name))
            return GLib.SOURCE_CONTINUE

        def finished(process, result):
            process.wait_finish(result)
            folder.cleanup()
            if self.test_id:
                GLib.source_remove(self.test_id)
                self.test_id = 0
            self.test_button.set_label(_("Test"))
            self.test_button.set_sensitive(True)
        step()
        self.test_id = GLib.timeout_add(int(surround_test.STEP * 1000), step)
        player.wait_async(None, finished)

    def closing(self, *_args):
        # Leave the screen at once, so the desktop's closing effect starts without
        # waiting for the audio system.
        self.set_visible(False)
        if self.push_id:
            GLib.source_remove(self.push_id)
            self.push()
        if self.save_id:
            GLib.source_remove(self.save_id)
            self.save()
        if self.watcher:
            self.watcher.force_exit()
        self.worker.shutdown(wait=True)
        return False


class App(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID)
        about = Gio.SimpleAction.new("about", None)
        about.connect("activate", self.about)
        self.add_action(about)
        leave = Gio.SimpleAction.new("quit", None)
        leave.connect("activate", lambda *_args: self.props.active_window
                      and self.props.active_window.close())
        self.add_action(leave)
        self.set_accels_for_action("app.quit", ["<Control>q", "<Control>w"])

    def do_activate(self):
        window = self.props.active_window
        if window is None:
            load_css()
            load_icons()
            try:
                tuned = tuning.read(engine.TUNING_FILE)
                window = Window(self, engine.Settings(tuned), engine.Live())
            except tuning.TuningError:
                window = self.missing_tuning()
        window.present()

    def missing_tuning(self):
        view = Adw.ToolbarView(content=Adw.StatusPage(
            icon_name="audio-speakers-symbolic", title=_("The speaker tuning is missing"),
            description=_("Run install.sh to copy it from your Windows partition.")))
        view.add_top_bar(Adw.HeaderBar())
        return Adw.ApplicationWindow(application=self, title="Vivobook Sound",
                                     default_width=480, default_height=400, content=view)

    def about(self, *_args):
        Adw.AboutDialog(
            application_name="Vivobook Sound", application_icon=APP_ID, version=VERSION,
            website="https://github.com/cschavezv03-ops/vivobook-speaker-tuning",
            license_type=Gtk.License.MIT_X11,
            comments=_("Uses the speaker tuning the manufacturer includes for your "
                       "laptop. Not affiliated with Dolby or ASUS, and contains none "
                       "of their code."),
        ).present(self.props.active_window)


def main():
    return App().run(sys.argv)


if __name__ == "__main__":
    sys.exit(main())
