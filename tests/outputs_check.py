"""Check, on the running system, how each kind of output is treated.

Creates silent virtual outputs, makes each one the default for a moment and
restores the previous default. Sound is interrupted for a few seconds.

    python3 tests/outputs_check.py
"""
import json
import pathlib
import re
import subprocess
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).parent.parent))
from vivobook_sound import engine, tuning  # noqa: E402

CASES = [  # name, channels, properties, expected kind, connection
    ("bluez_output.test_buds", 2, "device.api=bluez5 api.bluez5.profile=a2dp-sink",
     "headphones", "bluetooth"),
    ("bluez_output.test_call", 1, "device.api=bluez5 api.bluez5.profile=headset-head-unit",
     "off", "bluetooth"),
    ("bluez_output.test_box", 2, "device.api=bluez5 device.form-factor=portable",
     "external", "bluetooth"),
    ("alsa_output.usb-test_dongle", 2, "device.bus=usb node.description=2.4G-Wireless",
     "headphones", "usb"),
    ("alsa_output.usb-test_bar", 2, "device.bus=usb node.description=USB-Soundbar",
     "external", "usb"),
    ("alsa_output.test.hdmi-stereo", 2, "", "external", "hdmi"),
    ("alsa_output.test.hdmi-surround", 6, "", "off", "hdmi"),
    ("test_virtual", 2, "", "off", "other"),
]


def run(*cmd):
    return subprocess.run(cmd, capture_output=True, text=True).stdout.strip()


def preferred():
    """The output the user pinned, or None if the system chooses."""
    found = re.search(r"key:'default.configured.audio.sink' value:'(.*?)' type",
                      run("pw-metadata", "0", "default.configured.audio.sink"))
    return json.loads(found[1])["name"] if found else None


def links(node):
    """Names of the nodes that feed `node`."""
    out, here = set(), False
    for line in run("pw-link", "-l").splitlines():
        if not line.startswith(" "):
            here = line.startswith(node + ":playback")
        elif here and "|<-" in line:
            out.add(line.split("|<-")[1].strip().rsplit(":", 1)[0])
    return out


def main():
    live, failures = engine.Live(), 0
    settings = engine.Settings(tuning.load(engine.TUNING_FILE))
    before, pinned = run("pactl", "get-default-sink"), preferred()
    modules = []
    silence = subprocess.Popen(["pacat", "--raw", "--client-name=check", "/dev/zero"])

    def expect(label, sink, kind, connection):
        nonlocal failures
        time.sleep(0.9)
        _, values, output = live.find()
        fed = links(sink)
        filtered = "speaker_tuning.output" in fed
        mode = {"internal": 0, "headphones": 1, "external": 2}.get(kind)
        good = (output["kind"], output["connection"]) == (kind, connection) \
            and filtered == (kind != "off") and fed \
            and (mode is None or values["Output"] == mode)
        failures += not good
        print("ok " if good else "BAD", f"{label:34} {output['kind']:10} fed by {fed}")

    try:
        for name, channels, props, kind, connection in CASES:
            modules.append(run("pactl", "load-module", "module-null-sink",
                               f"sink_name={name}", f"channels={channels}",
                               f"sink_properties={props}" if props else "rate=48000"))
            run("pactl", "set-default-sink", name)
            expect(name, name, kind, connection)
        name = CASES[0][0]
        run("pactl", "set-default-sink", name)
        for chosen in ("off", "external"):
            live.send_outputs({**settings.general["outputs"], name: chosen})
            expect(f"{name} -> {chosen}", name, chosen, "bluetooth")
    finally:
        live.send_outputs(settings.general["outputs"])
        # Pinning an output that was not pinned would stop the system from
        # switching to headphones when they connect.
        run("wpctl", "clear-default")
        if pinned:
            run("pactl", "set-default-sink", pinned)
        for module in modules:
            run("pactl", "unload-module", module)
    expect("back to the previous output", before, live.find()[2]["auto"],
           live.find()[2]["connection"])
    failures += preferred() != pinned
    print("ok " if preferred() == pinned else "BAD", "preference restored:", pinned)
    silence.kill()
    print("failures:", failures)
    return bool(failures)


if __name__ == "__main__":
    sys.exit(main())
