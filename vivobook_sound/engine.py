"""User settings, and how they reach the running filter.

Settings live in state.json. Every change is pushed to the running filter and
also written to its config file, so the next session starts the same way.
"""
import copy
import json
import os
import pathlib
import subprocess

from . import NAME, hearing, tuning

HOME = pathlib.Path.home()
CONFIG = pathlib.Path(os.environ.get("XDG_CONFIG_HOME") or HOME / ".config")
DATA = pathlib.Path(os.environ.get("XDG_DATA_HOME") or HOME / ".local/share")
TUNING_FILE = DATA / NAME / "tuning.xml"
STATE_FILE = CONFIG / NAME / "state.json"
FILTER_FILE = CONFIG / "pipewire/filter-chain.conf.d/speaker-tuning.conf"
FILTER_NODE = "speaker_tuning"

# Bands of the 10-band equalizer, on centres the engine resolves exactly.
GEQ_FREQ = [47, 141, 234, 469, 1031, 2250, 3750, 5813, 9000, 13875]
GEQ_RANGE = 12.0
CHANNELS = ["FL", "FR", "FC", "LFE", "RL", "RR", "SL", "SR"]

KINDS = ("headphones", "external", "off")  # what the user can choose per output
OUTPUTS_SETTING = "speaker-tuning.outputs"

# "outputs" holds the kinds chosen by the user; the rest are detected.
GENERAL = {"enabled": True, "profile": "music", "loudness": False, "sink": "",
           "outputs": {}}


class EngineError(Exception):
    """The running filter could not be reached."""


def _write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


def _valid(value, default):
    """Accept a stored setting only if it has the shape of its default."""
    if isinstance(default, bool):
        return isinstance(value, bool)
    if isinstance(default, float):
        return (isinstance(value, (int, float)) and not isinstance(value, bool)
                and 0 <= value <= 1)
    if isinstance(default, list):
        return (isinstance(value, list) and len(value) == len(default)
                and all(isinstance(v, (int, float)) and abs(v) <= GEQ_RANGE
                        for v in value))
    if isinstance(default, dict):
        return (isinstance(value, dict)
                and all(isinstance(k, str) and v in KINDS for k, v in value.items()))
    return isinstance(value, str)


class Settings:
    def __init__(self, tuned, path=STATE_FILE):
        self.tuned = tuned
        self.path = path
        self.general = copy.deepcopy(GENERAL)
        self.changes = {name: {} for name in tuned["profiles"]}
        try:
            stored = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            stored = {}
        if not isinstance(stored, dict):
            stored = {}
        for key, default in GENERAL.items():
            if _valid(stored.get(key), default):
                self.general[key] = stored[key]
        if self.general["profile"] not in tuned["profiles"]:
            self.general["profile"] = GENERAL["profile"]
        saved = stored.get("profiles")
        for name, changes in (saved if isinstance(saved, dict) else {}).items():
            if name in self.changes and isinstance(changes, dict):
                defaults = tuned["profiles"][name]["defaults"]
                self.changes[name] = {
                    k: v for k, v in changes.items()
                    if k in defaults and _valid(v, defaults[k])
                    and (k != "ieq" or v == "off" or v in tuned["ieq"])}

    @property
    def profile(self):
        return self.general["profile"]

    def current(self):
        """Effective settings of the active profile."""
        out = copy.deepcopy(self.tuned["profiles"][self.profile]["defaults"])
        out.update(copy.deepcopy(self.changes[self.profile]))
        return out

    def set(self, key, value):
        """Change a setting of the active profile."""
        if value == self.tuned["profiles"][self.profile]["defaults"][key]:
            self.changes[self.profile].pop(key, None)
        else:
            self.changes[self.profile][key] = value

    def reset(self):
        self.changes[self.profile] = {}

    def modified(self):
        return bool(self.changes[self.profile])

    def save(self):
        _write(self.path, json.dumps(
            {**self.general, "profiles": self.changes}, indent=2) + "\n")

    def controls(self):
        """Values for every control of the plugin."""
        t, now = self.tuned["profiles"][self.profile], self.current()
        flat = [0.0] * tuning.BANDS
        out = {
            "Enabled": self.general["enabled"],
            "Pregain": t["pregain"], "Ceiling": -0.3,
            "IEQ Amount": t["ieq_amount"] if now["ieq"] != "off" else 0,
            "MBC": t["mbc"], "Regulator": t["regulator"],
            "Surround": now["surround_amount"] if now["surround"] else 0,
            "Surround Boost": t["surround_boost"],
            "Speaker Angle": t["speaker_angle"],
            "Dialog": now["dialog_amount"] if now["dialog"] else 0,
            "Leveler": now["leveler_amount"] if now["leveler"] else 0,
            "Level Target": t["level_target"],
        }
        bands = {
            "MB Top": t["mb_top"], "MB Thr": t["mb_threshold"],
            "MB Slope": t["mb_slope"], "Freq": self.tuned["freq"],
            "EQ": t["eq"], "IEQ": self.tuned["ieq"].get(now["ieq"], flat),
            "User": [hearing.interpolate(f, GEQ_FREQ, now["geq"])
                     for f in self.tuned["freq"]],
            "Loud": hearing.loudness_slopes(self.tuned["freq"])
                    if self.general["loudness"] else flat,
            "Thr": t["threshold"], "Iso": t["isolated"],
        }
        for name, values in bands.items():
            for i, value in enumerate(values, 1):
                out[f"{name} {i}"] = value
        return {k: round(float(v), 4) for k, v in out.items()}


def render(controls, sink):
    """The filter-chain config that starts the filter with these values."""
    values = "\n".join(f'              "{k}" = {v}' for k, v in controls.items())
    inputs = " ".join(f'"tuning:In {c}"' for c in CHANNELS)
    return f"""# Written by Vivobook Sound; changes made here are lost.
context.modules = [
  {{ name = libpipewire-module-filter-chain
    args = {{
      node.description = "Vivobook Sound"
      media.name = "Vivobook Sound"
      filter.graph = {{
        nodes = [
          {{ type = ladspa name = tuning plugin = speaker_tuning label = speaker_tuning
            control = {{
{values}
            }}
          }}
        ]
        inputs = [ {inputs} ]
        outputs = [ "tuning:Out L" "tuning:Out R" ]
      }}
      audio.rate = 48000
      capture.props = {{
        node.name = "{FILTER_NODE}"
        media.class = Audio/Sink
        audio.channels = {len(CHANNELS)}
        audio.position = [ {" ".join(CHANNELS)} ]
        filter.smart = true
        filter.smart.name = "speaker-tuning"
        filter.smart.target = {{ node.name = {json.dumps(sink)} }}
      }}
      playback.props = {{
        node.name = "{FILTER_NODE}.output"
        audio.channels = 2
        audio.position = [ FL FR ]
        node.passive = true
        stream.dont-remix = true
      }}
    }}
  }}
]
"""


def write_filter(settings, path=FILTER_FILE):
    _write(path, render(settings.controls(), settings.general["sink"]))


class Live:
    """Talks to the running filter through PipeWire's own tools."""

    def __init__(self, run=subprocess.run):
        self._run = run
        self._node = None
        self._sent = {}

    def _output(self, *cmd):
        try:
            done = self._run(cmd, capture_output=True, text=True, timeout=5)
        except (OSError, subprocess.TimeoutExpired) as err:
            raise EngineError(str(err)) from err
        return done.stdout

    def find(self):
        """(id, values, output) of the running filter; raises if there is none.

        `output` is what the WirePlumber script says is in use, or None.
        """
        try:
            objects = json.loads(self._output("pw-dump") or "[]")
        except ValueError as err:
            raise EngineError(str(err)) from err
        for obj in objects:
            info = obj.get("info") or {}
            if (info.get("props") or {}).get("node.name") != FILTER_NODE:
                continue
            node, values = obj["id"], {}
            for props in (info.get("params") or {}).get("Props") or []:
                flat = props.get("params") or []
                values.update(zip(flat[::2], flat[1::2]))
            values = {k.removeprefix("tuning:"): v for k, v in values.items()}
            return node, values, self._reported_output(objects, node)
        raise EngineError("filter not running")

    @staticmethod
    def _reported_output(objects, node):
        for obj in objects:
            for item in obj.get("metadata") or []:
                if (item.get("subject"), item.get("key")) == (
                        node, "speaker-tuning.output"):
                    value = item.get("value")
                    return value if isinstance(value, dict) else json.loads(value)
        return None

    def send_outputs(self, outputs):
        """Hand the user's choice of kind per output to WirePlumber."""
        self._output("wpctl", "settings", "--save", OUTPUTS_SETTING,
                     json.dumps(outputs))

    def forget(self):
        """The filter may have restarted: look it up and send all again."""
        self._node, self._sent = None, {}

    def push(self, controls):
        """Send the values that changed since the last push."""
        if self._node is None:
            self._node = self.find()[0]
        new = {k: v for k, v in controls.items() if self._sent.get(k) != v}
        if not new:
            return
        params = " ".join(f'"tuning:{k}" {v}' for k, v in new.items())
        self._output("pw-cli", "set-param", str(self._node), "Props",
                     f"{{ params = [ {params} ] }}")
        self._sent.update(new)
