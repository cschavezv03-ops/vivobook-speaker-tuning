#!/usr/bin/env bash
# Install for the current user; no root needed.
#   ./install.sh [--xml FILE | --windows DIR] [--profile NAME]
set -euo pipefail
cd "$(dirname "$0")"

data=${XDG_DATA_HOME:-$HOME/.local/share}
conf=${XDG_CONFIG_HOME:-$HOME/.config}
tuning=$data/vivobook-speaker-tuning/tuning.xml
xml='' windows='' profile=music
while [ $# -gt 0 ]; do
    case $1 in
        --xml) xml=${2:?}; shift 2 ;;
        --windows) windows=${2:?}; shift 2 ;;
        --profile) profile=${2:?}; shift 2 ;;
        *) sed -n '2,3s/^# *//p' "$0"; exit 2 ;;
    esac
done

make --no-print-directory

if [ -n "$xml" ]; then
    install -Dm600 "$xml" "$tuning"
elif [ -n "$windows" ] || [ ! -f "$tuning" ]; then
    bash tools/find-tuning.sh "$tuning" ${windows:+"$windows"}
fi

# The internal speakers are the ALSA sink whose card has a speaker port.
sink=$(LC_ALL=C pactl -f json list sinks | python3 -c '
import json, sys
for s in json.load(sys.stdin):
    if s["name"].startswith("alsa_output.") and any(
            "speaker" in p["name"].lower() for p in s["ports"]):
        print(s["name"])
        break
')
[ -n "$sink" ] || { echo "No internal speaker output found." >&2; exit 1; }
echo "Speakers: $sink"

chain=$conf/pipewire/filter-chain.conf.d
mkdir -p "$chain" "$conf/wireplumber/wireplumber.conf.d" \
         "$conf/systemd/user/filter-chain.service.d"
python3 tools/dax2conf.py "$tuning" --profile "$profile" --sink "$sink" \
        -o "$chain/speaker-tuning.conf"
install -Dm755 build/speaker_tuning.so "$HOME/.local/lib/ladspa/speaker_tuning.so"
install -Dm755 tools/speaker-tuning "$HOME/.local/bin/speaker-tuning"
install -Dm644 wireplumber/speaker-tuning.lua \
        "$data/wireplumber/scripts/speaker-tuning.lua"
cat > "$conf/wireplumber/wireplumber.conf.d/speaker-tuning.conf" <<CONF
wireplumber.components = [
  {
    name = speaker-tuning.lua, type = script/lua
    arguments = { target.sink = "$sink" }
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
CONF
cat > "$conf/systemd/user/filter-chain.service.d/speaker-tuning.conf" <<'CONF'
[Service]
Environment=LADSPA_PATH=%h/.local/lib/ladspa:/usr/lib64/ladspa:/usr/lib/ladspa
CONF

systemctl --user daemon-reload
systemctl --user restart wireplumber
systemctl --user enable filter-chain.service
systemctl --user restart filter-chain.service

for _ in $(seq 20); do
    if "$HOME/.local/bin/speaker-tuning" status 2>/dev/null; then
        echo "Installed. Compare with: speaker-tuning off / speaker-tuning on"
        exit 0
    fi
    sleep 0.25
done
echo "The filter did not start: journalctl --user -u filter-chain" >&2
exit 1
