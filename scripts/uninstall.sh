#!/usr/bin/env bash
# Remove the ZiVoip services, code and nginx site. Data is kept unless --purge is given.
# Asterisk itself is not removed; its original configs are in /etc/asterisk/zivoip-backup-*.
set -euo pipefail
PURGE=0; [ "${1:-}" = "--purge" ] && PURGE=1
systemctl disable --now zivoip-panel zivoip-smart-router zivoip-sip-firewall 2>/dev/null || true
rm -f /etc/systemd/system/zivoip-panel.service /etc/systemd/system/zivoip-smart-router.service \
      /etc/systemd/system/zivoip-sip-firewall.service /usr/local/sbin/zivoip-sip-firewall
systemctl daemon-reload
iptables -D INPUT -p udp --dport 5060 -j ZIVOIP-SIP 2>/dev/null || true
iptables -F ZIVOIP-SIP 2>/dev/null || true; iptables -X ZIVOIP-SIP 2>/dev/null || true
rm -f /etc/nginx/sites-enabled/zivoip.conf /etc/nginx/sites-available/zivoip.conf
nginx -t >/dev/null 2>&1 && systemctl reload nginx || true
rm -rf /opt/zivoip
if [ "$PURGE" = 1 ]; then
  rm -rf /var/lib/zivoip /etc/zivoip /etc/asterisk/zivoip-*.conf /var/lib/asterisk/sounds/custom/zivoip /var/lib/asterisk/moh/zivoip
  echo "ZiVoip removed, including data."
else
  echo "ZiVoip removed. Data kept in /var/lib/zivoip and /etc/zivoip (use --purge to delete)."
fi
