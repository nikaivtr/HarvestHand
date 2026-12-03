#!/usr/bin/env bash
set -Eeuo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
SOURCE_APP="$SCRIPT_DIR/app"
REQUIREMENTS="$SCRIPT_DIR/requirements-arm64.txt"
INSTALL_DIR="${HOME:?Run this installer as a normal user}/.local/lib/harvesthand"
APP_DIR="$INSTALL_DIR/app"
VENV_DIR="$INSTALL_DIR/.venv"
VERSION="$(<"$SCRIPT_DIR/VERSION")"
EXPECTED_MODEL_SHA256="A3BEAE02514A4DCF16C32C9425A80DC71E0B2E90F008B2626BFEBAE7E47D6238"
MIN_FREE_KIB=2097152

fail() {
    printf 'HarvestHand installer: %s\n' "$*" >&2
    exit 1
}

write_desktop_entry() {
    local applications_dir desktop_file desktop_copy
    applications_dir="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
    desktop_file="$applications_dir/harvesthand.desktop"
    mkdir -p "$applications_dir"
    sed "s|@INSTALL_DIR@|$INSTALL_DIR|g" "$SCRIPT_DIR/harvesthand.desktop" > "$desktop_file"
    chmod 644 "$desktop_file"

    if [[ -d "$HOME/Desktop" ]]; then
        desktop_copy="$HOME/Desktop/HarvestHand.desktop"
        cp "$desktop_file" "$desktop_copy"
        chmod +x "$desktop_copy"
    fi
}

[[ "$(id -u)" -ne 0 ]] || fail "Do not run with sudo. Run as the desktop user; the installer will request sudo only if system prerequisites are missing."
[[ -d "$SOURCE_APP" && -f "$SOURCE_APP/main.py" ]] || fail "The package app/ directory is missing."
[[ -f "$REQUIREMENTS" && -f "$SCRIPT_DIR/VERSION" ]] || fail "Package requirements or VERSION file is missing."

for required in "$SOURCE_APP/models/card_model.json" "$SOURCE_APP/cardscan/marker_ids.json" "$SOURCE_APP/cardscan/target_verification.json" "$SOURCE_APP/img/logos/hhlogo.png"; do
    [[ -f "$required" ]] || fail "Required runtime file is missing: $required"
done

actual_model_sha256="$(sha256sum "$SOURCE_APP/models/card_model.json" | awk '{print $1}')"
[[ "$actual_model_sha256" == "$EXPECTED_MODEL_SHA256" ]] || fail "The bundled recognition model checksum does not match the audited model."

[[ "$(uname -m)" == "aarch64" ]] || fail "This package targets 64-bit ARM (aarch64), not $(uname -m)."
[[ "$(dpkg --print-architecture)" == "arm64" ]] || fail "The OS package architecture is not arm64."
[[ -r /etc/os-release ]] || fail "Cannot identify the operating system."
. /etc/os-release
[[ "${VERSION_CODENAME:-}" == "bookworm" ]] || fail "This package targets Raspberry Pi OS / Debian 12 Bookworm."
[[ -r /proc/device-tree/model ]] || fail "Cannot confirm this is a Raspberry Pi."
pi_model="$(tr -d '\000' < /proc/device-tree/model)"
[[ "$pi_model" == *"Raspberry Pi"* ]] || fail "This package targets Raspberry Pi hardware; detected: $pi_model."

available_kib="$(df -Pk "$HOME" | awk 'END {print $4}')"
[[ "$available_kib" =~ ^[0-9]+$ ]] || fail "Could not determine free space on the installation filesystem."
if (( available_kib < MIN_FREE_KIB )); then
    available_gib="$(awk -v kib="$available_kib" 'BEGIN {printf "%.2f", kib / 1048576}')"
    fail "Only ${available_gib} GiB is free on the installation filesystem. At least 2.00 GiB is required; nothing has been installed."
fi

missing_system_packages=()
command -v python3 >/dev/null 2>&1 || missing_system_packages+=(python3)
if ! dpkg-query -W -f='${db:Status-Abbrev}' python3-venv 2>/dev/null | grep -q '^ii'; then
    missing_system_packages+=(python3-venv)
fi

if ((${#missing_system_packages[@]})); then
    command -v sudo >/dev/null 2>&1 || fail "Missing system prerequisites (${missing_system_packages[*]}) and sudo is unavailable."
    printf 'The installer needs these Raspberry Pi OS packages: %s\n' "${missing_system_packages[*]}"
    read -r -p "Install them with apt? [y/N] " answer
    [[ "$answer" =~ ^[Yy]$ ]] || fail "System prerequisites were not installed."
    sudo apt-get update
    sudo apt-get install -y "${missing_system_packages[@]}"
fi

python_minor="$(python3 -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')"
[[ "$python_minor" == "3.11" ]] || fail "Python 3.11 is required for the verified Bookworm ARM64 wheels; found Python $python_minor."

if [[ -f "$INSTALL_DIR/.installed-version" ]]; then
    installed_version="$(<"$INSTALL_DIR/.installed-version")"
    [[ "$installed_version" == "$VERSION" ]] || fail "Version $installed_version is already installed. Run uninstall.sh before installing a different package version."
    [[ -x "$INSTALL_DIR/launch.sh" && -x "$VENV_DIR/bin/python" ]] || fail "The existing installation is incomplete; inspect it before reinstalling."
    write_desktop_entry
    printf 'HarvestHand %s is already installed; desktop entries were checked.\n' "$VERSION"
    exit 0
fi

if [[ -e "$INSTALL_DIR" && ! -f "$INSTALL_DIR/.installing-version" ]]; then
    fail "$INSTALL_DIR already exists but is not a recognized HarvestHand installation. No files were overwritten."
fi

mkdir -p "$INSTALL_DIR"
printf '%s\n' "$VERSION" > "$INSTALL_DIR/.installing-version"
mkdir -p "$APP_DIR"
cp -R "$SOURCE_APP/." "$APP_DIR/"

if [[ ! -x "$VENV_DIR/bin/python" ]]; then
    python3 -m venv "$VENV_DIR"
fi

"$VENV_DIR/bin/python" -m pip install \
    --no-cache-dir \
    --only-binary=:all: \
    --index-url https://pypi.org/simple \
    --requirement "$REQUIREMENTS"

(
    cd "$APP_DIR"
    HARVESTHAND_CARD_MODEL="$APP_DIR/models/card_model.json" \
        "$VENV_DIR/bin/python" -c '
import cv2
import numpy
import pygame
from cardscan import features, marker, model

loaded = model.load_model()
if loaded is None:
    raise SystemExit("The bundled model is invalid or incompatible with this scanner.")
if loaded.get("feature_version") != features.PREPROCESS_VERSION:
    raise SystemExit("The bundled model and preprocessing versions do not match.")
if not hasattr(cv2, "aruco") or not marker.available():
    raise SystemExit("OpenCV ArUco support is unavailable.")
print(f"pygame-ce {pygame.version.ver}; numpy {numpy.__version__}; OpenCV {cv2.__version__}")
print(f"Recognition model feature version {loaded['feature_version']}; classes {len(loaded['cards'])}")
'
)

cat > "$INSTALL_DIR/launch.sh" <<'LAUNCHER'
#!/usr/bin/env bash
set -euo pipefail

INSTALL_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
export HARVESTHAND_CARD_MODEL="$INSTALL_DIR/app/models/card_model.json"
cd "$INSTALL_DIR/app"
exec "$INSTALL_DIR/.venv/bin/python" "$INSTALL_DIR/app/launch.py" "$@"
LAUNCHER
chmod +x "$INSTALL_DIR/launch.sh"

printf '%s\n' "$VERSION" > "$INSTALL_DIR/.installed-version"
rm -f -- "$INSTALL_DIR/.installing-version"
write_desktop_entry

printf 'HarvestHand %s is installed.\n' "$VERSION"
printf 'Launch it from the Applications menu or the HarvestHand desktop icon.\n'
