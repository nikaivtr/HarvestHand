#!/usr/bin/env bash
set -Eeuo pipefail

[[ "$(id -u)" -ne 0 ]] || {
    printf 'Run this as the desktop user, not with sudo.\n' >&2
    exit 1
}

INSTALL_DIR="${HOME:?Run this as the desktop user}/.local/lib/harvesthand"
APPLICATIONS_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
DESKTOP_FILE="$APPLICATIONS_DIR/harvesthand.desktop"
DESKTOP_COPY="$HOME/Desktop/HarvestHand.desktop"

if [[ ! -d "$INSTALL_DIR" ]]; then
    printf 'HarvestHand is not installed at %s.\n' "$INSTALL_DIR"
    exit 0
fi

[[ "$INSTALL_DIR" == "$HOME/.local/lib/harvesthand" ]] || {
    printf 'Refusing to remove unexpected path: %s\n' "$INSTALL_DIR" >&2
    exit 1
}

printf 'This removes the HarvestHand app and its private Python environment.\n'
printf 'Saved game data in %s is preserved.\n' "${XDG_DATA_HOME:-$HOME/.local/share}/harvesthand"
read -r -p "Uninstall HarvestHand? [y/N] " answer
[[ "$answer" =~ ^[Yy]$ ]] || {
    printf 'Uninstall cancelled.\n'
    exit 0
}

rm -rf -- "$INSTALL_DIR"
rm -f -- "$DESKTOP_FILE"
if [[ -f "$DESKTOP_COPY" ]]; then
    rm -f -- "$DESKTOP_COPY"
fi
printf 'HarvestHand was uninstalled. Saved game data was not removed.\n'
