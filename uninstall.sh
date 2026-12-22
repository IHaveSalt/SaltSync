#!/usr/bin/env bash
# Removes SaltSync from the app menu and deletes its Python packages.
# Your music, and SaltSync's memory of it, are left alone.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
share="${XDG_DATA_HOME:-$HOME/.local/share}"
rm -f "$share/applications/saltsync.desktop" "$share/icons/hicolor/scalable/apps/saltsync.svg"
rm -rf "$here/.venv"
echo "Removed. SaltSync's memory is still in $share/saltsync. Delete that too for a clean slate."
