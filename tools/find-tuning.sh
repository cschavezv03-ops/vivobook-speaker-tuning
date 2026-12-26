#!/usr/bin/env bash
# Copy the Dolby tuning of this laptop's codec out of a Windows installation.
#   find-tuning.sh OUTPUT.xml [WINDOWS_ROOT]
# Without WINDOWS_ROOT, every unmounted NTFS partition is mounted read-only,
# searched and unmounted again. Nothing is ever written to Windows.
set -euo pipefail

out=${1:?usage: find-tuning.sh OUTPUT.xml [WINDOWS_ROOT]}
root=${2:-}

patterns=()
while read -r vendor subsystem; do
    patterns+=("DEV_${vendor: -4}_SUBSYS_${subsystem#0x}_*.xml")
done < <(awk '/^Vendor Id:/ {v=$3} /^Subsystem Id:/ {if (v ~ /^0x10ec/) print v, $3}' \
         /proc/asound/card*/codec*)
[ ${#patterns[@]} -gt 0 ] || { echo "No Realtek codec found." >&2; exit 1; }

search() {
    local repo=$1/Windows/System32/DriverStore/FileRepository pattern found
    [ -d "$repo" ] || return 1
    for pattern in "${patterns[@]}"; do
        # Several driver versions may coexist: take the newest.
        found=$(find "$repo" -maxdepth 2 -ipath '*/dax3_ext*' -iname "$pattern" \
                -printf '%T@\t%p\n' 2>/dev/null | sort -rn | head -n1 | cut -f2-)
        if [ -n "$found" ]; then
            install -Dm600 "$found" "$out"
            echo "Tuning found: $(basename "$found")"
            return 0
        fi
    done
    return 1
}

if [ -n "$root" ]; then
    search "$root" && exit 0
else
    while read -r dev; do
        mnt=$(findmnt -nro TARGET -S "$dev" | head -n1 || true)
        if [ -n "$mnt" ]; then
            search "$(printf '%b' "$mnt")" && exit 0
            continue
        fi
        udisksctl mount -b "$dev" -o ro >/dev/null || continue
        mnt=$(findmnt -nro TARGET -S "$dev" | head -n1)
        ok=1; search "$(printf '%b' "$mnt")" || ok=0
        udisksctl unmount -b "$dev" >/dev/null || true
        [ $ok = 1 ] && exit 0
    done < <(lsblk -nrpo NAME,FSTYPE | awk '$2 == "ntfs" {print $1}')
fi
echo "No Dolby DAX3 tuning for ${patterns[*]} was found." >&2
exit 1
