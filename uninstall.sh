#!/usr/bin/env bash
# Remove what install.sh put in place. Your settings stay in
# ~/.config/vivobook-speaker-tuning in case you install it again.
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
      "$HOME/.local/bin/speaker-tuning" "$HOME/.local/bin/vivobook-sound" \
      "$data/applications/io.github.cschavezv03_ops.VivobookSound.desktop" \
      "$data/icons/hicolor/scalable/apps/io.github.cschavezv03_ops.VivobookSound.svg"
rm -rf "$data/vivobook-speaker-tuning/app"
wpctl settings --delete speaker-tuning.outputs >/dev/null 2>&1 || true
systemctl --user daemon-reload
if [ -n "$(ls -A "$chain" 2>/dev/null)" ]; then
    systemctl --user restart filter-chain.service   # other filters remain
else
    systemctl --user disable --now filter-chain.service
fi
systemctl --user restart wireplumber
echo "Uninstalled."
