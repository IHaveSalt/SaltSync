#!/usr/bin/env bash
# Installs SaltSync for this user and adds it to the app menu. No sudo needed.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
share="${XDG_DATA_HOME:-$HOME/.local/share}"

if ! python3 -c 'import sys; sys.exit(sys.version_info < (3, 10))' 2>/dev/null; then
    echo "SaltSync needs Python 3.10 or newer."; exit 1
fi
if ! python3 -c 'import ensurepip, venv' 2>/dev/null; then
    echo "One system package is missing. Run this, then run install.sh again:"
    echo "  sudo apt install python3-venv"; exit 1
fi

echo "Setting up (about 550 MB, a minute or two)"
python3 -m venv "$here/.venv"
"$here/.venv/bin/python" -m pip install --quiet --upgrade pip
"$here/.venv/bin/python" -m pip install --quiet -r "$here/requirements.txt"

icon="$share/icons/hicolor/scalable/apps/saltsync.svg"
mkdir -p "$share/applications" "$(dirname "$icon")"
cp "$here/saltsync/assets/icon.svg" "$icon"
cat > "$share/applications/saltsync.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=SaltSync
Comment=IHaveSalt's YT Downloader
Exec="$here/.venv/bin/python" -m saltsync
Path=$here
Icon=$icon
Terminal=false
Categories=AudioVideo;Audio;Network;
StartupWMClass=saltsync
X-GNOME-UsesNotifications=true
EOF
# A running Plasma remembers that an icon was missing. Tell it to look again.
command -v dbus-send >/dev/null && \
    dbus-send --session --type=signal /KIconLoader org.kde.KIconLoader.iconChanged int32:0 2>/dev/null || true
command -v kbuildsycoca6 >/dev/null && kbuildsycoca6 >/dev/null 2>&1 || true
echo "Done. SaltSync is in your app menu."
