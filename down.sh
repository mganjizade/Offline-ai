#!/usr/bin/env bash
set -euo pipefail
unit=mtg-local-ai.service
systemctl --user show-environment >/dev/null
if systemctl --user is-active --quiet "$unit"; then
    systemctl --user stop "$unit"
fi
echo "Local AI stopped."
