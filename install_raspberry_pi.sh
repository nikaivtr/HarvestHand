#!/usr/bin/env bash
set -Eeuo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
INSTALLER="$SCRIPT_DIR/deployment/install.sh"

if [[ ! -f "$INSTALLER" ]]; then
    printf 'The Raspberry Pi deployment package is missing: %s\n' "$INSTALLER" >&2
    exit 1
fi

exec bash "$INSTALLER" "$@"
