#!/usr/bin/env bash
set -Eeuo pipefail

LAUNCHER="${HOME:?Run HarvestHand as the desktop user}/.local/lib/harvesthand/launch.sh"

if [[ ! -x "$LAUNCHER" ]]; then
    printf 'HarvestHand is not installed. Use the deployment package installer first.\n' >&2
    exit 1
fi

exec "$LAUNCHER" "$@"
