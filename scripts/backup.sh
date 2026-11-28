#!/usr/bin/env bash
# Back up ZiVoip settings, databases, generated Asterisk files, prompts and recordings.
# Usage: sudo /opt/zivoip/scripts/backup.sh [target-dir]   (default /var/backups/zivoip)
set -euo pipefail
TARGET=${1:-/var/backups/zivoip}
mkdir -p "$TARGET"
FILE="$TARGET/zivoip-$(date +%Y%m%d-%H%M%S).tar.gz"
# Consistent SQLite copies
TMP=$(mktemp -d)
for db in /var/lib/zivoip/panel/voip_panel.db /var/lib/zivoip/smart-router/smart_router.db; do
  [ -f "$db" ] && sqlite3 "$db" ".backup '$TMP/$(basename "$db")'"
done
tar -czf "$FILE" \
  -C "$TMP" . \
  -C / etc/zivoip \
  var/lib/zivoip/smart-router/services.json \
  $(cd / && ls -d etc/asterisk/zivoip-*.conf var/lib/asterisk/sounds/custom var/lib/asterisk/moh/zivoip var/spool/asterisk/monitor var/log/asterisk/zivoip_calls.log 2>/dev/null)
rm -rf "$TMP"
chmod 600 "$FILE"
echo "Backup written to $FILE"
