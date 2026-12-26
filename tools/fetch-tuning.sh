#!/usr/bin/env bash
# Get this laptop's speaker tuning from the driver package ASUS publishes for it.
#   fetch-tuning.sh OUTPUT.xml
# The package is checked against ASUS's own SHA-256, never run, and deleted after
# taking the one file that matches the codec. The tuning belongs to Dolby and ASUS:
# each laptop downloads its own copy, and this project does not distribute it.
set -euo pipefail

out=${1:?usage: fetch-tuning.sh OUTPUT.xml}
board=$(cat /sys/class/dmi/id/board_name 2>/dev/null || true)
case $board in
    M3607HA)
        codec=DEV_0256_SUBSYS_10433241
        url=https://dlcdnets.asus.com/pub/ASUS/nb/Image/Software/SoftwareandUtility/16649/ASUS_Z_V10.423.934.46_16649_3.exe
        sha=bceb2d4a91ae47f1825d759ce8f0f06b0bc46964cfccd4e8d2dbff27e43782f6 ;;
    *)
        exit 1 ;;    # no known package for this model
esac

# The same model could be sold with other speakers.
grep -qi "^Subsystem Id: 0x${codec##*_}" /proc/asound/card*/codec* || {
    echo "This $board has a different audio codec." >&2
    exit 1
}
command -v 7z >/dev/null || {
    echo "To download the tuning for $board: sudo dnf install 7zip" >&2
    exit 1
}
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
echo "Downloading the speaker tuning for $board from asus.com (8 MB)..."
curl -fsSL --proto '=https' --retry 2 --connect-timeout 10 --max-time 120 \
     -A "Mozilla/5.0" -o "$tmp/package" "$url" || {
    echo "The download failed." >&2
    exit 1
}
echo "$sha  $tmp/package" | sha256sum --check --status || {
    echo "The package is not the expected one; it was discarded." >&2
    exit 1
}
7z e -y -o"$tmp" "$tmp/package" .rsrc/ZIP/103 >/dev/null
7z e -y -o"$tmp/found" "$tmp/103" -r "${codec}_*.xml" >/dev/null
found=("$tmp"/found/*.xml)
[ -f "${found[0]}" ] || { echo "The package has no tuning for this codec." >&2; exit 1; }
install -Dm600 "${found[0]}" "$out"
echo "Tuning found: $(basename "${found[0]}")"
