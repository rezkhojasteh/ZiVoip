#!/usr/bin/env bash
# ZiVoip installer - Ubuntu 22.04 / 24.04
#
# Installs Asterisk (PJSIP + WebRTC), the ZiVoip panel, the Smart Router, nginx with
# HTTPS and the systemd services. Prepared for the Asiatech cloud fixed-line service.
#
# Usage:  sudo ./install.sh                 (interactive)
#         sudo ZIVOIP_DOMAIN=voip.example.com ZIVOIP_ADMIN_PASSWORD='...' \
#              ZIVOIP_LETSENCRYPT_EMAIL=you@example.com ./install.sh --yes
#
# Running it again upgrades the code and keeps /etc/zivoip/zivoip.env and all data.
set -euo pipefail

SRC_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PREFIX=/opt/zivoip
ENV_DIR=/etc/zivoip
ENV_FILE=$ENV_DIR/zivoip.env
DATA_DIR=/var/lib/zivoip
VENV=$PREFIX/venv
ASSUME_YES=0
SKIP_ASR=0

for arg in "$@"; do
  case "$arg" in
    -y|--yes) ASSUME_YES=1 ;;
    --no-asr) SKIP_ASR=1 ;;
    -h|--help) sed -n '2,12p' "$0"; exit 0 ;;
    *) echo "Unknown option: $arg" >&2; exit 2 ;;
  esac
done

c_green='\033[1;32m'; c_yellow='\033[1;33m'; c_red='\033[1;31m'; c_off='\033[0m'
info() { echo -e "${c_green}==>${c_off} $*"; }
warn() { echo -e "${c_yellow}!!${c_off} $*"; }
die()  { echo -e "${c_red}xx${c_off} $*" >&2; exit 1; }

ask() { # ask VAR "Question" "default"
  local var=$1 question=$2 default=${3:-} answer
  if [ -n "${!var:-}" ]; then return; fi
  if [ "$ASSUME_YES" = 1 ]; then printf -v "$var" '%s' "$default"; return; fi
  read -r -p "$question${default:+ [$default]}: " answer
  printf -v "$var" '%s' "${answer:-$default}"
}
ask_yes_no() { # ask_yes_no VAR "Question" y|n
  local var=$1 question=$2 default=$3 answer
  if [ -n "${!var:-}" ]; then return; fi
  if [ "$ASSUME_YES" = 1 ]; then printf -v "$var" '%s' "$default"; return; fi
  read -r -p "$question [$( [ "$default" = y ] && echo Y/n || echo y/N )]: " answer
  answer=${answer:-$default}
  case "$answer" in [Yy]*) printf -v "$var" y ;; *) printf -v "$var" n ;; esac
}
env_get() { [ -f "$ENV_FILE" ] && grep -E "^$1=" "$ENV_FILE" | tail -1 | cut -d= -f2- || true; }

[ "$(id -u)" = 0 ] || die "Run as root (sudo ./install.sh)."
. /etc/os-release
case "${ID}-${VERSION_ID}" in
  ubuntu-22.04|ubuntu-24.04) ;;
  *) warn "Tested on Ubuntu 22.04/24.04 only; detected ${PRETTY_NAME}. Continuing." ;;
esac

# ---------------------------------------------------------------- questions
UPGRADE=0
if [ -f "$ENV_FILE" ]; then
  UPGRADE=1
  info "Existing installation found ($ENV_FILE) - upgrading, settings are kept."
  ZIVOIP_DOMAIN=$(env_get ZIVOIP_DOMAIN)
else
  echo
  echo "ZiVoip installer - cloud PBX panel for Asiatech SIP trunks"
  echo "------------------------------------------------------------"
  ask ZIVOIP_DOMAIN "Domain name pointing to this server (e.g. voip.example.com)" ""
  [ -n "$ZIVOIP_DOMAIN" ] || die "A domain is required (HTTPS is needed for the browser phone)."
  ask ZIVOIP_ADMIN_USER "Panel admin username" "admin"
  if [ -z "${ZIVOIP_ADMIN_PASSWORD:-}" ] && [ "$ASSUME_YES" = 0 ]; then
    read -r -s -p "Panel admin password (empty = generate a random one): " ZIVOIP_ADMIN_PASSWORD; echo
  fi
  if [ -z "${ZIVOIP_ADMIN_PASSWORD:-}" ]; then
    ZIVOIP_ADMIN_PASSWORD=$(openssl rand -base64 18 | tr -d '/+=' | cut -c1-16)
    GENERATED_PASSWORD=1
  fi
  ask ZIVOIP_LETSENCRYPT_EMAIL "E-mail for a Let's Encrypt certificate (empty = self-signed)" ""
  ask ZIVOIP_PUBLIC_IP "Public IPv4 if this server is behind NAT (empty = not behind NAT)" ""
  ask_yes_no ZIVOIP_ENABLE_FIREWALL "Allow SIP (UDP 5060) only from the Asiatech trunk?" y
  if [ "$SKIP_ASR" = 0 ]; then
    ask_yes_no ZIVOIP_INSTALL_ASR "Install offline speech recognition (Vosk, ~100 MB download) for Smart Router?" y
  fi
fi
ZIVOIP_ADMIN_USER=${ZIVOIP_ADMIN_USER:-admin}
ZIVOIP_ENABLE_FIREWALL=${ZIVOIP_ENABLE_FIREWALL:-n}
ZIVOIP_INSTALL_ASR=${ZIVOIP_INSTALL_ASR:-n}
[ "$SKIP_ASR" = 1 ] && ZIVOIP_INSTALL_ASR=n

# ---------------------------------------------------------------- packages
info "Installing system packages (Asterisk, nginx, Python, ffmpeg)..."
export DEBIAN_FRONTEND=noninteractive
apt-get update -q
ASTERISK_PKGS="asterisk asterisk-core-sounds-en-gsm asterisk-moh-opsound-gsm"
if command -v asterisk >/dev/null 2>&1 && ! dpkg -s asterisk >/dev/null 2>&1; then
  warn "Asterisk is already installed from source ($(asterisk -V)); keeping it."
  ASTERISK_PKGS=""
fi
apt-get install -y -q $ASTERISK_PKGS \
  nginx python3 python3-venv python3-pip ffmpeg sox sqlite3 openssl curl unzip iptables \
  certbot ca-certificates
id asterisk >/dev/null 2>&1 || die "The asterisk user was not created by the asterisk package."

# ---------------------------------------------------------------- code
info "Copying ZiVoip to $PREFIX ..."
mkdir -p "$PREFIX"
for dir in panel smart_router asterisk deploy scripts docs; do
  rm -rf "${PREFIX:?}/$dir"
  cp -a "$SRC_DIR/$dir" "$PREFIX/$dir"
done
cp -a "$SRC_DIR/requirements.txt" "$SRC_DIR/requirements-asr.txt" "$SRC_DIR/.env.example" "$PREFIX/"
[ -f "$SRC_DIR/VERSION" ] && cp "$SRC_DIR/VERSION" "$PREFIX/"
find "$PREFIX" -name '__pycache__' -prune -exec rm -rf {} +
chmod +x "$PREFIX/smart_router/agi/route_call.py" "$PREFIX/scripts/"*.sh

info "Creating Python virtualenv..."
[ -x "$VENV/bin/python" ] || python3 -m venv "$VENV"
"$VENV/bin/pip" install -q --upgrade pip
"$VENV/bin/pip" install -q -r "$PREFIX/requirements.txt"
if [ "$ZIVOIP_INSTALL_ASR" = y ]; then
  "$VENV/bin/pip" install -q -r "$PREFIX/requirements-asr.txt" || warn "Vosk could not be installed; Smart Router will run without ASR."
fi

# ---------------------------------------------------------------- configuration
mkdir -p "$ENV_DIR" "$DATA_DIR/panel" "$DATA_DIR/smart-router" "$PREFIX/models"
if [ "$UPGRADE" = 0 ]; then
  info "Writing $ENV_FILE ..."
  SECRET=$(openssl rand -base64 48 | tr -d '\n')
  sed -e "s|^ZIVOIP_DOMAIN=.*|ZIVOIP_DOMAIN=$ZIVOIP_DOMAIN|" \
      -e "s|^ZIVOIP_SIP_WS_URL=.*|ZIVOIP_SIP_WS_URL=wss://$ZIVOIP_DOMAIN/ws|" \
      -e "s|^ZIVOIP_SECRET_KEY=.*|ZIVOIP_SECRET_KEY=$SECRET|" \
      -e "s|^ZIVOIP_ADMIN_USER=.*|ZIVOIP_ADMIN_USER=$ZIVOIP_ADMIN_USER|" \
      -e "s|^ZIVOIP_ADMIN_PASSWORD=.*|ZIVOIP_ADMIN_PASSWORD=|" \
      "$SRC_DIR/.env.example" > "$ENV_FILE"
fi
chown root:asterisk "$ENV_DIR" "$ENV_FILE"
chmod 750 "$ENV_DIR"; chmod 640 "$ENV_FILE"

# ---------------------------------------------------------------- Asterisk
info "Configuring Asterisk..."
BACKUP=/etc/asterisk/zivoip-backup-$(date +%Y%m%d-%H%M%S)
mkdir -p "$BACKUP"
for f in extensions.conf pjsip.conf http.conf rtp.conf musiconhold.conf modules.conf; do
  [ -f "/etc/asterisk/$f" ] && cp -a "/etc/asterisk/$f" "$BACKUP/"
  sed -e "s|@@PYTHON@@|$VENV/bin/python|g" \
      -e "s|@@PANEL_SCRIPT@@|$PREFIX/panel/voip_panel_app.py|g" \
      "$PREFIX/asterisk/$f" > "/etc/asterisk/$f"
done
if [ -n "${ZIVOIP_PUBLIC_IP:-}" ]; then
  sed -i -e "s|^;external_media_address=@@PUBLIC_IP@@|external_media_address=$ZIVOIP_PUBLIC_IP|" \
         -e "s|^;external_signaling_address=@@PUBLIC_IP@@|external_signaling_address=$ZIVOIP_PUBLIC_IP|" \
         /etc/asterisk/pjsip.conf
fi
for f in zivoip-generated-ivr.conf zivoip-generated-pjsip.conf zivoip-generated-moh.conf zivoip-smart-router.conf; do
  touch "/etc/asterisk/$f"
done
mkdir -p /var/lib/asterisk/sounds/custom /var/lib/asterisk/moh/zivoip /var/spool/asterisk/monitor /var/spool/asterisk/tmp
touch /var/log/asterisk/zivoip_calls.log
chown -R asterisk:asterisk /etc/asterisk /var/lib/asterisk/sounds/custom /var/lib/asterisk/moh/zivoip \
  /var/spool/asterisk/monitor /var/spool/asterisk/tmp /var/log/asterisk/zivoip_calls.log "$DATA_DIR"
chmod 750 "$DATA_DIR" "$DATA_DIR"/*

# ---------------------------------------------------------------- speech models
if [ "$ZIVOIP_INSTALL_ASR" = y ]; then
  for model in vosk-model-small-fa-0.42 vosk-model-small-en-us-0.15; do
    if [ ! -d "$PREFIX/models/$model" ]; then
      info "Downloading speech model $model ..."
      if curl -fL --retry 3 -# -o "/tmp/$model.zip" "https://alphacephei.com/vosk/models/$model.zip"; then
        unzip -q -o "/tmp/$model.zip" -d "$PREFIX/models" && rm -f "/tmp/$model.zip"
      else
        warn "Could not download $model. Download it later into $PREFIX/models (see docs/SMART_ROUTER.md)."
      fi
    fi
  done
fi

# ---------------------------------------------------------------- services
info "Installing systemd services..."
cp "$PREFIX/deploy/systemd/zivoip-panel.service" "$PREFIX/deploy/systemd/zivoip-smart-router.service" /etc/systemd/system/
install -m 755 "$PREFIX/deploy/firewall/zivoip-sip-firewall.sh" /usr/local/sbin/zivoip-sip-firewall
cp "$PREFIX/deploy/systemd/zivoip-sip-firewall.service" /etc/systemd/system/
systemctl daemon-reload

# First admin: created by init-db from the env variables, then removed from the env.
if [ "$UPGRADE" = 0 ]; then
  runuser -u asterisk -- env ZIVOIP_ADMIN_USER="$ZIVOIP_ADMIN_USER" ZIVOIP_ADMIN_PASSWORD="$ZIVOIP_ADMIN_PASSWORD" \
    "$VENV/bin/python" "$PREFIX/panel/voip_panel_app.py" set-admin-password "$ZIVOIP_ADMIN_USER" "$ZIVOIP_ADMIN_PASSWORD" >/dev/null
fi

if [ "$ZIVOIP_ENABLE_FIREWALL" = y ]; then
  systemctl enable --now zivoip-sip-firewall.service || warn "SIP firewall could not be applied."
fi
if command -v ufw >/dev/null && ufw status | grep -q "Status: active"; then
  info "ufw is active - opening HTTP/HTTPS, SIP and RTP ports."
  ufw allow 80/tcp >/dev/null; ufw allow 443/tcp >/dev/null
  ufw allow 5060/udp >/dev/null; ufw allow 10000:20000/udp >/dev/null
fi

systemctl enable asterisk >/dev/null 2>&1 || true
systemctl restart asterisk
sleep 3
systemctl enable zivoip-panel zivoip-smart-router >/dev/null
systemctl restart zivoip-panel zivoip-smart-router

# ---------------------------------------------------------------- nginx + TLS
info "Configuring nginx..."
SSL_DIR=$ENV_DIR/ssl
SSL_CERT=$SSL_DIR/selfsigned.crt
SSL_KEY=$SSL_DIR/selfsigned.key
LE_LIVE=/etc/letsencrypt/live/$ZIVOIP_DOMAIN
if [ -f "$LE_LIVE/fullchain.pem" ]; then
  SSL_CERT=$LE_LIVE/fullchain.pem; SSL_KEY=$LE_LIVE/privkey.pem
elif [ ! -f "$SSL_CERT" ]; then
  mkdir -p "$SSL_DIR"
  openssl req -x509 -nodes -days 825 -newkey rsa:2048 -subj "/CN=$ZIVOIP_DOMAIN" \
    -keyout "$SSL_KEY" -out "$SSL_CERT" >/dev/null 2>&1
  chmod 600 "$SSL_KEY"
fi
write_nginx() {
  sed -e "s|@@DOMAIN@@|$ZIVOIP_DOMAIN|g" -e "s|@@SSL_CERT@@|$1|g" -e "s|@@SSL_KEY@@|$2|g" \
    "$PREFIX/deploy/nginx/zivoip.conf.template" > /etc/nginx/sites-available/zivoip.conf
  ln -sf /etc/nginx/sites-available/zivoip.conf /etc/nginx/sites-enabled/zivoip.conf
  nginx -t && systemctl reload nginx
}
mkdir -p /var/www/html
systemctl enable --now nginx >/dev/null 2>&1 || true
write_nginx "$SSL_CERT" "$SSL_KEY"

if [ -n "${ZIVOIP_LETSENCRYPT_EMAIL:-}" ] && [ ! -f "$LE_LIVE/fullchain.pem" ]; then
  info "Requesting a Let's Encrypt certificate for $ZIVOIP_DOMAIN ..."
  if certbot certonly --webroot -w /var/www/html -d "$ZIVOIP_DOMAIN" --non-interactive --agree-tos \
       -m "$ZIVOIP_LETSENCRYPT_EMAIL" --deploy-hook "systemctl reload nginx"; then
    write_nginx "$LE_LIVE/fullchain.pem" "$LE_LIVE/privkey.pem"
  else
    warn "Let's Encrypt failed (DNS not pointing here yet, or port 80 blocked). A self-signed certificate is in use."
    warn "Retry later with: sudo $PREFIX/scripts/enable-letsencrypt.sh you@example.com"
  fi
fi

# ---------------------------------------------------------------- summary
sleep 2
for svc in asterisk zivoip-panel zivoip-smart-router nginx; do
  if systemctl is-active --quiet "$svc"; then info "$svc: running"; else warn "$svc: NOT running (journalctl -u $svc)"; fi
done
echo
echo "------------------------------------------------------------"
echo " ZiVoip is installed:  https://$ZIVOIP_DOMAIN/"
if [ "$UPGRADE" = 0 ]; then
  echo " Admin user:           $ZIVOIP_ADMIN_USER"
  if [ "${GENERATED_PASSWORD:-0}" = 1 ]; then
    echo " Admin password:       $ZIVOIP_ADMIN_PASSWORD   (generated - change it after login)"
  else
    echo " Admin password:       the one you entered"
  fi
fi
echo " Settings:             $ENV_FILE"
echo " Next step:            add your Asiatech line in the panel (docs/ASIATECH.md)"
echo "------------------------------------------------------------"
