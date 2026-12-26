#!/usr/bin/env bash
# Remove everything install.sh put in place (the repository is left alone).
set -euo pipefail

data=${XDG_DATA_HOME:-$HOME/.local/share}
conf=${XDG_CONFIG_HOME:-$HOME/.config}
chain=$conf/pipewire/filter-chain.conf.d

rm -f "$chain/speaker-tuning.conf" \
      "$conf/wireplumber/wireplumber.conf.d/speaker-tuning.conf" \
      "$conf/systemd/user/filter-chain.service.d/speaker-tuning.conf" \
      "$data/wireplumber/scripts/speaker-tuning.lua" \
      "$data/vivobook-speaker-tuning/tuning.xml" \
      "$HOME/.local/lib/ladspa/speaker_tuning.so" \
      "$HOME/.local/bin/speaker-tuning"
systemctl --user daemon-reload
if [ -n "$(ls -A "$chain" 2>/dev/null)" ]; then
    systemctl --user restart filter-chain.service   # other filters remain
else
    systemctl --user disable --now filter-chain.service
fi
systemctl --user restart wireplumber
echo "Uninstalled."
