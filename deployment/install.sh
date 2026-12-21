#!/usr/bin/env bash
set -Eeuo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
SOURCE_APP="$SCRIPT_DIR/app"
REQUIREMENTS=""
INSTALL_DIR="${HOME:?Run this installer as a normal user}/.local/lib/harvesthand"
APP_DIR="$INSTALL_DIR/app"
VENV_DIR="$INSTALL_DIR/.venv"
VENV_STAGING="$INSTALL_DIR/.venv.installing"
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
[[ -f "$SCRIPT_DIR/VERSION" ]] || fail "Package VERSION file is missing."

for required in "$SOURCE_APP/models/card_model.json" "$SOURCE_APP/cardscan/marker_ids.json" "$SOURCE_APP/cardscan/target_verification.json" "$SOURCE_APP/img/logos/hhlogo.png"; do
    [[ -f "$required" ]] || fail "Required runtime file is missing: $required"
done

actual_model_sha256="$(sha256sum "$SOURCE_APP/models/card_model.json" | awk '{print $1}')"
[[ "$actual_model_sha256" == "$EXPECTED_MODEL_SHA256" ]] || fail "The bundled recognition model checksum does not match the audited model."

[[ "$(uname -m)" == "aarch64" ]] || fail "This package targets 64-bit ARM (aarch64), not $(uname -m)."
[[ "$(dpkg --print-architecture)" == "arm64" ]] || fail "The OS package architecture is not arm64."
[[ -r /etc/os-release ]] || fail "Cannot identify the operating system."
. /etc/os-release
case "${VERSION_CODENAME:-}" in
    bookworm|trixie) ;;
    *) fail "This package targets 64-bit Raspberry Pi OS / Debian 12 Bookworm or Debian 13 Trixie." ;;
esac
[[ -r /proc/device-tree/model ]] || fail "Cannot confirm this is a Raspberry Pi."
pi_model="$(tr -d '\000' < /proc/device-tree/model)"
[[ "$pi_model" == *"Raspberry Pi"* ]] || fail "This package targets Raspberry Pi hardware; detected: $pi_model."

available_kib="$(df -Pk "$HOME" | awk 'END {print $4}')"
[[ "$available_kib" =~ ^[0-9]+$ ]] || fail "Could not determine free space on the installation filesystem."
if (( available_kib < MIN_FREE_KIB )); then
    available_gib="$(awk -v kib="$available_kib" 'BEGIN {printf "%.2f", kib / 1048576}')"
    fail "Only ${available_gib} GiB is free on the installation filesystem. At least 2.00 GiB is required; nothing has been installed."
fi

required_system_packages=(
    python3-venv
    libc6
    libgcc-s1
    libstdc++6
    zlib1g
    libdbus-1-3
    libdecor-0-0
    libdrm2
    libegl1
    libgbm1
    libgl1
    libgles1
    libgles2
    libopengl0
    libpulse0
    libsamplerate0
    libudev1
    libwayland-client0
    libwayland-cursor0
    libwayland-egl1
    libx11-6
    libxcursor1
    libxext6
    libxfixes3
    libxi6
    libxrandr2
    libxss1
    libxkbcommon0
)
if apt-cache show python3-picamera2 2>/dev/null | grep -q '^Package: python3-picamera2$'; then
    required_system_packages+=(python3-picamera2)
else
    printf 'Picamera2 is not available from the configured apt sources; USB cameras will still be supported.\n'
fi
case "$VERSION_CODENAME" in
    bookworm) required_system_packages+=(libasound2 libpipewire-0.3-0) ;;
    trixie) required_system_packages+=(libasound2t64 libpipewire-0.3-0t64) ;;
esac

missing_system_packages=()
command -v python3 >/dev/null 2>&1 || missing_system_packages+=(python3)
for package in "${required_system_packages[@]}"; do
    if ! dpkg-query -W -f='${db:Status-Abbrev}' "$package" 2>/dev/null | grep -q '^ii'; then
        missing_system_packages+=("$package")
    fi
done

if ((${#missing_system_packages[@]})); then
    command -v sudo >/dev/null 2>&1 || fail "Missing system prerequisites or runtime libraries (${missing_system_packages[*]}) and sudo is unavailable."
    printf 'The installer needs these Raspberry Pi OS system packages: %s\n' "${missing_system_packages[*]}"
    read -r -p "Install them with apt? [y/N] " answer
    [[ "$answer" =~ ^[Yy]$ ]] || fail "System prerequisites were not installed."
    sudo apt-get update
    sudo apt-get install -y "${missing_system_packages[@]}"
fi

python_minor="$(python3 -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')"
case "$VERSION_CODENAME:$python_minor" in
    bookworm:3.11) REQUIREMENTS="$SCRIPT_DIR/requirements-arm64.txt" ;;
    trixie:3.13) REQUIREMENTS="$SCRIPT_DIR/requirements-arm64-py313.txt" ;;
    *) fail "Unsupported OS/Python combination: $VERSION_CODENAME with Python $python_minor. Supported: Bookworm/Python 3.11 or Trixie/Python 3.13." ;;
esac
[[ -f "$REQUIREMENTS" ]] || fail "Runtime requirements file is missing: $REQUIREMENTS"
RUNTIME_TARGET="$VERSION_CODENAME:$python_minor"

upgrade_existing=0
if [[ -f "$INSTALL_DIR/.installed-version" ]]; then
    installed_version="$(<"$INSTALL_DIR/.installed-version")"
    installed_runtime=""
    if [[ -f "$INSTALL_DIR/.runtime-target" ]]; then
        installed_runtime="$(<"$INSTALL_DIR/.runtime-target")"
    fi

    if [[ "$installed_version" == "$VERSION" && "$installed_runtime" == "$RUNTIME_TARGET" \
        && -x "$INSTALL_DIR/launch.sh" && -x "$VENV_DIR/bin/python" ]] \
        && "$VENV_DIR/bin/python" -c 'import sys; raise SystemExit(sys.version_info[:2] != tuple(map(int, sys.argv[1].split("."))))' "$python_minor" >/dev/null 2>&1; then
        write_desktop_entry
        printf 'HarvestHand %s is already installed for %s; desktop entries were checked.\n' "$VERSION" "$RUNTIME_TARGET"
        exit 0
    fi

    case "$installed_version:$VERSION" in
        1.0.0:1.0.2|1.0.1:1.0.2|1.0.2:1.0.2) upgrade_existing=1 ;;
        *) fail "Version $installed_version is already installed. This installer can upgrade 1.0.0 or 1.0.1 to $VERSION; uninstall other versions first." ;;
    esac
fi

if [[ -e "$INSTALL_DIR" && ! -f "$INSTALL_DIR/.installing-version" && "$upgrade_existing" -ne 1 ]]; then
    fail "$INSTALL_DIR already exists but is not a recognized HarvestHand installation. No files were overwritten."
fi

mkdir -p "$INSTALL_DIR"
printf '%s\n' "$VERSION" > "$INSTALL_DIR/.installing-version"
mkdir -p "$APP_DIR"
cp -R "$SOURCE_APP/." "$APP_DIR/"

if [[ -e "$VENV_STAGING" ]]; then
    rm -rf -- "$VENV_STAGING"
fi
python3 -m venv "$VENV_STAGING"

"$VENV_STAGING/bin/python" -m pip install \
    --no-cache-dir \
    --only-binary=:all: \
    --index-url https://pypi.org/simple \
    --requirement "$REQUIREMENTS"

(
    cd "$APP_DIR"
    HARVESTHAND_CARD_MODEL="$APP_DIR/models/card_model.json" \
        "$VENV_STAGING/bin/python" -c '
import cv2
import numpy
import pygame
import sys
from cardscan import features, marker, model

loaded = model.load_model()
if loaded is None:
    raise SystemExit("The bundled model is invalid or incompatible with this scanner.")
if loaded.get("feature_version") != features.PREPROCESS_VERSION:
    raise SystemExit("The bundled model and preprocessing versions do not match.")
if not hasattr(cv2, "aruco") or not marker.available():
    raise SystemExit("OpenCV ArUco support is unavailable.")
sys.path.append("/usr/lib/python3/dist-packages")
print(f"pygame-ce {pygame.version.ver}; numpy {numpy.__version__}; OpenCV {cv2.__version__}")
print(f"Recognition model feature version {loaded['feature_version']}; classes {len(loaded['cards'])}")
try:
    from picamera2 import Picamera2
except ImportError:
    print("Picamera2 is unavailable; USB camera capture remains supported.")
else:
    print(f"Picamera2 {Picamera2.__module__} is available")
'
)

if [[ -e "$VENV_DIR" ]]; then
    rm -rf -- "$VENV_DIR"
fi
mv "$VENV_STAGING" "$VENV_DIR"

cat > "$INSTALL_DIR/launch.sh" <<'LAUNCHER'
#!/usr/bin/env bash
set -euo pipefail

INSTALL_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
export HARVESTHAND_CARD_MODEL="$INSTALL_DIR/app/models/card_model.json"
cd "$INSTALL_DIR/app"
exec "$INSTALL_DIR/.venv/bin/python" "$INSTALL_DIR/app/launch.py" "$@"
LAUNCHER
chmod +x "$INSTALL_DIR/launch.sh"

printf '%s\n' "$RUNTIME_TARGET" > "$INSTALL_DIR/.runtime-target"
printf '%s\n' "$VERSION" > "$INSTALL_DIR/.installed-version"
rm -f -- "$INSTALL_DIR/.installing-version"
write_desktop_entry

printf 'HarvestHand %s is installed.\n' "$VERSION"
printf 'Launch it from the Applications menu or the HarvestHand desktop icon.\n'
