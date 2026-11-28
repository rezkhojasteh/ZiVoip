#!/bin/sh
# ZiVoip SIP firewall: only the trunk provider may send SIP to UDP 5060.
# Internet SIP scanners are dropped; WebRTC users connect over HTTPS (/ws) instead.
# Allowed sources: every IPv4 address of $ZIVOIP_TRUNK_HOST + $ZIVOIP_TRUNK_IPS.
set -eu
IPT=$(command -v iptables || echo /usr/sbin/iptables)
CHAIN=ZIVOIP-SIP
HOST="${ZIVOIP_TRUNK_HOST:-voip.asiatech.ir}"
IPS="$(getent ahostsv4 "$HOST" 2>/dev/null | awk '{print $1}' | sort -u) ${ZIVOIP_TRUNK_IPS:-}"

if [ -z "$(echo "$IPS" | tr -d ' ')" ]; then
  echo "zivoip-sip-firewall: could not resolve $HOST and ZIVOIP_TRUNK_IPS is empty; leaving SIP open" >&2
  exit 0
fi

$IPT -N "$CHAIN" 2>/dev/null || true
$IPT -F "$CHAIN"
for ip in $IPS; do
  $IPT -A "$CHAIN" -s "$ip" -j ACCEPT
done
$IPT -A "$CHAIN" -s 127.0.0.1 -j ACCEPT
$IPT -A "$CHAIN" -j DROP
$IPT -C INPUT -p udp --dport 5060 -j "$CHAIN" 2>/dev/null || $IPT -I INPUT 1 -p udp --dport 5060 -j "$CHAIN"
echo "zivoip-sip-firewall: SIP allowed from: $IPS"
