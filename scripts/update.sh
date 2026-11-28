#!/usr/bin/env bash
# Update ZiVoip from a git checkout (or an extracted release) and re-run the installer.
# Settings in /etc/zivoip/zivoip.env and all data are kept.
# Usage: cd ZiVoip && git pull && sudo ./scripts/update.sh
set -euo pipefail
cd "$(dirname "$0")/.."
/opt/zivoip/scripts/backup.sh >/dev/null 2>&1 || true
exec ./install.sh --yes
