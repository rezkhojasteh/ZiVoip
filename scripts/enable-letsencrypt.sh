#!/usr/bin/env bash
# Switch the ZiVoip nginx site from the self-signed certificate to Let's Encrypt.
# Usage: sudo /opt/zivoip/scripts/enable-letsencrypt.sh you@example.com
set -euo pipefail
EMAIL=${1:?usage: enable-letsencrypt.sh <email>}
DOMAIN=$(grep -E '^ZIVOIP_DOMAIN=' /etc/zivoip/zivoip.env | cut -d= -f2-)
certbot certonly --webroot -w /var/www/html -d "$DOMAIN" --non-interactive --agree-tos -m "$EMAIL" \
  --deploy-hook "systemctl reload nginx"
sed -e "s|@@DOMAIN@@|$DOMAIN|g" \
    -e "s|@@SSL_CERT@@|/etc/letsencrypt/live/$DOMAIN/fullchain.pem|g" \
    -e "s|@@SSL_KEY@@|/etc/letsencrypt/live/$DOMAIN/privkey.pem|g" \
    /opt/zivoip/deploy/nginx/zivoip.conf.template > /etc/nginx/sites-available/zivoip.conf
nginx -t && systemctl reload nginx
echo "Let's Encrypt certificate enabled for $DOMAIN"
