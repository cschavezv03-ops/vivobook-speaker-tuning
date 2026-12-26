#!/usr/bin/env bash
# Install for the current user; no root needed.
#   ./install.sh [--xml FILE | --windows DIR]
set -euo pipefail
cd "$(dirname "$0")"

data=${XDG_DATA_HOME:-$HOME/.local/share}
conf=${XDG_CONFIG_HOME:-$HOME/.config}
app=$data/vivobook-speaker-tuning
tuning=$app/tuning.xml
xml='' windows=''
while [ $# -gt 0 ]; do
    case $1 in
        --xml) xml=${2:?}; shift 2 ;;
        --windows) windows=${2:?}; shift 2 ;;
        *) sed -n '2,3s/^# *//p' "$0"; exit 2 ;;
    esac
done

missing=()
for tool in gcc make pactl; do
    command -v "$tool" >/dev/null || missing+=("$tool")
done
python3 -c 'import gi; gi.require_version("Adw", "1")
from gi.repository import Adw; Adw.ToggleGroup' 2>/dev/null || missing+=("GTK 4 for Python")
if [ ${#missing[@]} -gt 0 ]; then
    printf 'Missing: %s\n' "${missing[@]}" >&2
    echo "sudo dnf install gcc make pulseaudio-utils python3-gobject libadwaita" >&2
    exit 1
fi
make --no-print-directory

# The manufacturer's speaker tuning is optional. Asked for explicitly, it must work.
if [ -n "$xml" ]; then
    install -Dm600 "$xml" "$tuning"
elif [ -n "$windows" ]; then
    bash tools/find-tuning.sh "$tuning" "$windows"
elif [ ! -f "$tuning" ]; then
    bash tools/fetch-tuning.sh "$tuning" || bash tools/find-tuning.sh "$tuning" || true
fi
[ -f "$tuning" ] || echo "Using the neutral tuning for the internal speakers."

# Where the filter starts; from then on it follows the output in use. Prefer the
# internal speakers: the ALSA sink whose card has a speaker port.
sink=$(LC_ALL=C pactl -f json list sinks | python3 -c '
import json, sys
for s in json.load(sys.stdin):
    if s["name"].startswith("alsa_output.") and any(
            "speaker" in p["name"].lower() for p in s["ports"]):
        print(s["name"])
        break
')
[ -n "$sink" ] || sink=$(pactl get-default-sink)
echo "Output: $sink"

mkdir -p "$conf/pipewire/filter-chain.conf.d" "$conf/wireplumber/wireplumber.conf.d" \
         "$conf/systemd/user/filter-chain.service.d"
rm -rf "$app/app"
install -Dm644 -t "$app/app/vivobook_sound" vivobook_sound/*.py
install -Dm644 -t "$app/app/vivobook_sound/locale" vivobook_sound/locale/*.po
install -Dm755 build/speaker_tuning.so "$HOME/.local/lib/ladspa/speaker_tuning.so"
mkdir -p "$HOME/.local/bin"
for command in cli:speaker-tuning app:vivobook-sound; do
    target=$HOME/.local/bin/${command#*:}
    printf '#!/bin/sh\nPYTHONPATH="%s" exec python3 -m vivobook_sound.%s "$@"\n' \
           "$app/app" "${command%:*}" > "$target"
    chmod 755 "$target"
done
id=io.github.cschavezv03_ops.VivobookSound
install -Dm644 data/icon.svg "$data/icons/hicolor/scalable/apps/$id.svg"
mkdir -p "$data/applications"
sed "s|^Exec=.*|Exec=$HOME/.local/bin/vivobook-sound|" data/app.desktop \
    > "$data/applications/$id.desktop"
install -Dm644 wireplumber/speaker-tuning.lua \
        "$data/wireplumber/scripts/speaker-tuning.lua"
cat > "$conf/wireplumber/wireplumber.conf.d/speaker-tuning.conf" <<CONF
wireplumber.components = [
  {
    name = speaker-tuning.lua, type = script/lua
    arguments = { internal.sink = "$sink" }
    provides = custom.speaker-tuning
  }
  # A "wants" loads the script without making WirePlumber depend on it: if the
  # script ever breaks, audio keeps working.
  {
    type = virtual, provides = custom.speaker-tuning-loader
    wants = [ custom.speaker-tuning ]
  }
]
wireplumber.profiles = {
  main = { custom.speaker-tuning-loader = required }
}
wireplumber.settings.schema = {
  speaker-tuning.outputs = {
    name = "Speaker tuning outputs"
    description = "Kind of each output, when it is not the detected one"
    type = "object"
    default = {}
  }
}
CONF
cat > "$conf/systemd/user/filter-chain.service.d/speaker-tuning.conf" <<'CONF'
[Service]
Environment=LADSPA_PATH=%h/.local/lib/ladspa:/usr/lib64/ladspa:/usr/lib/ladspa
CONF

systemctl --user daemon-reload
systemctl --user restart wireplumber
PYTHONPATH=$app/app python3 -m vivobook_sound.cli setup --sink "$sink"
systemctl --user enable filter-chain.service
systemctl --user restart filter-chain.service

for _ in $(seq 20); do
    if "$HOME/.local/bin/speaker-tuning" status 2>/dev/null; then
        echo "Installed. Open \"Vivobook Sound\" from the applications menu."
        exit 0
    fi
    sleep 0.25
done
echo "The filter did not start: journalctl --user -u filter-chain" >&2
exit 1
