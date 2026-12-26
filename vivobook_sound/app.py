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

PROFILES = {
    "dynamic": ("Dinámico", "starred-symbolic",
                "Para el uso diario: voces claras y sonido amplio."),
    "movie": ("Película", "camera-video-symbolic",
              "Envolvente, diálogos claros y volumen parejo entre escenas."),
    "music": ("Música", "folder-music-symbolic",
              "Fiel a la mezcla original, sin efectos espaciales."),
    "game": ("Juego", "applications-games-symbolic",
             "Envolvente para situar los sonidos, sin tocar las voces."),
    "voice": ("Voz", "audio-input-microphone-symbolic",
              "Llamadas, clases y pódcast: las palabras por delante."),
    "custom": ("Personalizado", "preferences-other-symbolic",
               "Tu propia combinación, desde un punto de partida neutro."),
}
IEQ = {
    "off": ("Desactivado", "Sin ajuste automático del tono."),
    "detailed": ("Detallado", "Más presencia y brillo."),
    "balanced": ("Equilibrado", "Graves, voces y agudos en equilibrio."),
    "warm": ("Cálido", "Más cuerpo y agudos suaves."),
}
EFFECTS = {
    "surround": ("Sonido envolvente",
                 "Amplía la escena y sitúa los canales de películas 5.1 y 7.1"),
    "dialog": ("Realce de diálogos", "Destaca las voces sobre la música y los efectos"),
    "leveler": ("Volumen uniforme",
                "Reduce los saltos de volumen entre contenidos y escenas"),
}
KINDS = {
    "headphones": "Auriculares",
    "external": "Altavoces externos",
    "off": "Sin cambios",
}
CONNECTIONS = {
    "internal": ("audio-speakers-symbolic", ""),
    "wired": ("audio-headphones-symbolic", ""),
    "bluetooth": ("audio-headphones-symbolic", " · Bluetooth"),
    "usb": ("audio-headset-symbolic", " · USB"),
    "hdmi": ("video-display-symbolic", " · HDMI"),
    "other": ("audio-card-symbolic", ""),
}
CSS = """
.profile { padding: 14px 6px; border-radius: 14px;
  transition: background 200ms ease-out, color 200ms ease-out,
    box-shadow 200ms ease-out, transform 150ms ease-out; }
window:not(.still) .profile:active { transform: scale(.96); }
.output-icon, .fades { transition: background 250ms ease-out, color 250ms ease-out,
  opacity 200ms ease-out; }
.profile:checked { background: var(--accent-bg-color); color: var(--accent-fg-color); }
.profile image { -gtk-icon-size: 24px; }
.output-icon { -gtk-icon-size: 28px; padding: 12px; border-radius: 99px;
  background: color-mix(in srgb, var(--accent-bg-color) 18%, transparent);
  color: var(--accent-color); }
.output-icon.off { background: color-mix(in srgb, currentColor 8%, transparent);
  color: inherit; opacity: .6; }
.plain-list { background: none; }
.band-value { font-size: 11px; font-weight: 600; }
.band-freq { font-size: 11px; }
"""


def hz(freq):
    if freq < 1000:
        return str(freq)
    return f"{freq / 1000:.1f}".rstrip("0").rstrip(".").replace(".", ",") + "k"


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
        name_for(self.scale, f"Intensidad: {title}")
        line = Gtk.Box(spacing=8, margin_start=12, margin_end=12, margin_bottom=10)
        for widget in (Gtk.Label(label="Sutil", css_classes=["dim-label", "caption"]),
                       self.scale,
                       Gtk.Label(label="Intenso", css_classes=["dim-label", "caption"])):
            line.append(widget)
        if extra:
            line.append(extra)
        self.revealer = Gtk.Revealer(child=line)
        box.append(self.revealer)
        self.set_child(box)

        self.switch.bind_property("active", self.revealer, "reveal-child")
        self.switch.connect("notify::active", lambda *_: changed(
            "on", self.switch.get_active()))
        self.scale.connect("value-changed", lambda s: changed(
            "amount", round(s.get_value(), 2)))


class Window(Adw.ApplicationWindow):
    def __init__(self, app, settings, live):
        super().__init__(application=app, title="Vivobook Sound",
                         default_width=820, default_height=860,
                         width_request=420, height_request=400)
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
        self.banner = Adw.Banner(title="El procesador de sonido está detenido",
                                 button_label="Iniciar")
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
            hscrollbar_policy=Gtk.PolicyType.NEVER,
            child=Adw.Clamp(maximum_size=780, tightening_threshold=780, child=page)))
        for limit, flow_columns, vertical in ((720, 3, False), (500, 3, True)):
            point = Adw.Breakpoint.new(
                Adw.BreakpointCondition.parse(f"max-width: {limit}sp"))
            point.add_setter(self.flow, "max-children-per-line", flow_columns)
            if vertical:
                point.add_setter(self.ieq, "orientation", Gtk.Orientation.VERTICAL)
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
        menu.append("Acerca de Vivobook Sound", "app.about")
        button = Gtk.MenuButton(icon_name="open-menu-symbolic", menu_model=menu,
                                primary=True, tooltip_text="Menú principal")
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
                                 tooltip_text="Alternar entre mejorado y original")
        name_for(self.master, "Sonido mejorado")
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
            min_children_per_line=3, max_children_per_line=6,
            column_spacing=4, row_spacing=4)
        self.profile_buttons = {}
        first = None
        for key, (name, icon, _) in PROFILES.items():
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            box.append(Gtk.Image(icon_name=icon))
            box.append(Gtk.Label(label=name))
            button = Gtk.ToggleButton(child=box, group=first,
                                      css_classes=["card", "profile"])
            first = first or button
            name_for(button, name)
            button.connect("toggled", self.profile_chosen, key)
            self.profile_buttons[key] = button
            flow.append(button)
            button.get_parent().set_focusable(False)
        self.profile_text = motion.FadingLabel(xalign=0, wrap=True, hexpand=True,
                                               css_classes=["dim-label"])
        self.reset_button = Gtk.Button(label="Restablecer perfil",
                                       css_classes=["flat", "fades"],
                                       valign=Gtk.Align.CENTER)
        self.reset_button.connect("clicked", self.reset_profile)
        # Keeps its space while hidden, so nothing jumps while editing.
        foot = Gtk.Box(spacing=8)
        foot.append(self.profile_text)
        foot.append(self.reset_button)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.append(Gtk.Label(label="Perfil", xalign=0, css_classes=["heading"]))
        box.append(flow)
        box.append(foot)
        return box

    def equalizer_section(self):
        group = Adw.PreferencesGroup(title="Ecualizador")
        smart = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8,
                        margin_top=12, margin_bottom=12, margin_start=12, margin_end=12)
        smart.append(Gtk.Label(label="Ecualizador inteligente", xalign=0))
        self.ieq = Adw.ToggleGroup(homogeneous=True, hexpand=True)
        for key, (name, _) in IEQ.items():
            self.ieq.add(Adw.Toggle(name=key, label=name))
        self.ieq.connect("notify::active-name", self.ieq_changed)
        name_for(self.ieq, "Ecualizador inteligente")
        smart.append(self.ieq)
        self.ieq_text = motion.FadingLabel(xalign=0, wrap=True,
                                           css_classes=["dim-label", "caption"])
        smart.append(self.ieq_text)
        group.add(Adw.PreferencesRow(activatable=False, child=smart))

        manual = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin_top=12,
                         margin_bottom=12, margin_start=12, margin_end=12)
        head = Gtk.Box()
        head.append(Gtk.Label(label="Tu ecualización", xalign=0, hexpand=True))
        self.flat_button = Gtk.Button(label="Poner a cero", css_classes=["flat"])
        self.flat_button.connect("clicked", lambda *_: self.geq_flat())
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
            name_for(scale, f"{hz(freq).replace('k', ' kilo')}hercios, en decibelios")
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
        manual.append(bands)
        manual.append(Gtk.Label(label="Graves  ←  frecuencia (Hz)  →  Agudos",
                                css_classes=["dim-label", "caption"]))
        group.add(Adw.PreferencesRow(activatable=False, child=manual))
        return group

    def effects_section(self):
        group = Adw.PreferencesGroup(title="Efectos")
        self.test_button = Gtk.Button(label="Probar", valign=Gtk.Align.CENTER,
                                      tooltip_text="Reproduce sonidos a tu alrededor")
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
        group = Adw.PreferencesGroup(title="Escucha",
                                     description="Se aplica a todos los perfiles")
        self.kind = Adw.ComboRow(title="Tipo de salida")
        self.kind.connect("notify::selected", self.kind_changed)
        self.loudness = Adw.SwitchRow(
            title="Compensar a volumen bajo",
            subtitle="Refuerza los graves que el oído pierde al bajar el volumen")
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
        (self.add_css_class if reduced else self.remove_css_class)("still")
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

    def kind_changed(self, *_):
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

    def ieq_changed(self, *_):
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

    def reset_profile(self, *_):
        profile, before = self.settings.profile, self.settings.changes[
            self.settings.profile]
        self.settings.reset()
        self.fill()
        self.changed()
        toast = Adw.Toast(title=f"Perfil {PROFILES[profile][0]} restablecido",
                          button_label="Deshacer")

        def undo(*_):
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
            self.toasts.add_toast(Adw.Toast(title=f"No se pudo guardar: {err.strerror}"))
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

    def state_file_changed(self, *_):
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
        name = {"internal": "Altavoces del portátil",
                "wired": "Auriculares con cable"}.get(connection) or out.get("name")

        active = self.settings.general["enabled"] and kind != "off"
        if not self.settings.general["enabled"]:
            text = "Sonido original"
        elif active:
            text = f"Sonido mejorado · {PROFILES[self.settings.profile][0]}"
        elif optional:
            text = "Sin cambios en esta salida"
        elif connection == "bluetooth":
            text = "En llamada: sin cambios"
        else:
            text = "Sonido multicanal: se envía sin cambios"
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
        if optional:
            labels = [f"Automático ({KINDS[auto].lower()})", *KINDS.values()]
            chosen = self.settings.general["outputs"].get(self.output["key"])
            self.kind.set_subtitle(f"Cómo tratar «{GLib.markup_escape_text(name)}»")
        else:
            labels, chosen = ["Automático"], None
            self.kind.set_subtitle("Se reconoce sola")
        model = self.kind.get_model()
        if model is None or [i.get_string() for i in model] != labels:
            self.kind.set_model(Gtk.StringList.new(labels))
        self.kind.set_selected(self.output_choices.index(chosen))

    def filter_missing(self):
        self.live.forget()
        self.banner.set_revealed(True)

    def restart_filter(self, *_):
        self.save()
        try:
            Gio.Subprocess.new(["systemctl", "--user", "restart",
                                "filter-chain.service"], Gio.SubprocessFlags.NONE)
        except GLib.Error as err:
            self.toasts.add_toast(Adw.Toast(title=err.message))
            return
        GLib.timeout_add(1500, self.refresh)

    # -- surround test ------------------------------------------------------------
    def play_test(self, *_):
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
        names = iter([name for name, _ in surround_test.POSITIONS])

        def step():
            name = next(names, None)
            if name is None:
                self.test_id = 0
                return GLib.SOURCE_REMOVE
            self.test_button.set_label(name)
            return GLib.SOURCE_CONTINUE

        def finished(process, result):
            process.wait_finish(result)
            folder.cleanup()
            if self.test_id:
                GLib.source_remove(self.test_id)
                self.test_id = 0
            self.test_button.set_label("Probar")
            self.test_button.set_sensitive(True)
        step()
        self.test_id = GLib.timeout_add(int(surround_test.STEP * 1000), step)
        player.wait_async(None, finished)

    def closing(self, *_):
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
        leave.connect("activate", lambda *_: self.props.active_window
                      and self.props.active_window.close())
        self.add_action(leave)
        self.set_accels_for_action("app.quit", ["<Control>q", "<Control>w"])

    def do_activate(self):
        window = self.props.active_window
        if window is None:
            css = Gtk.CssProvider()
            css.load_from_string(CSS)
            Gtk.StyleContext.add_provider_for_display(
                Gdk.Display.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
            try:
                tuned = tuning.read(engine.TUNING_FILE)
                window = Window(self, engine.Settings(tuned), engine.Live())
            except tuning.TuningError:
                window = self.missing_tuning()
        window.present()

    def missing_tuning(self):
        view = Adw.ToolbarView(content=Adw.StatusPage(
            icon_name="audio-speakers-symbolic", title="Falta el ajuste de los altavoces",
            description="Ejecuta install.sh para copiarlo de tu partición de Windows."))
        view.add_top_bar(Adw.HeaderBar())
        return Adw.ApplicationWindow(application=self, title="Vivobook Sound",
                                     default_width=480, default_height=400, content=view)

    def about(self, *_):
        Adw.AboutDialog(
            application_name="Vivobook Sound", application_icon=APP_ID, version=VERSION,
            website="https://github.com/cschavezv03-ops/vivobook-speaker-tuning",
            license_type=Gtk.License.MIT_X11,
            comments="Usa el ajuste de altavoces que ASUS incluye para tu portátil. "
                     "No está afiliado a Dolby ni a ASUS y no contiene su código.",
        ).present(self.props.active_window)


def main():
    return App().run(sys.argv)


if __name__ == "__main__":
    sys.exit(main())
