#!/bin/sh
# Генерирует самоподписанный сертификат для локального HTTPS-стенда, если его нет.
# (В промышленном профиле используется сертификат от доверенного УЦ.)
set -eu
CERT_DIR=/etc/nginx/certs
mkdir -p "$CERT_DIR"
if [ ! -f "$CERT_DIR/ias.crt" ]; then
  openssl req -x509 -nodes -newkey rsa:2048 -days 365 \
    -keyout "$CERT_DIR/ias.key" -out "$CERT_DIR/ias.crt" \
    -subj "/CN=ias-pc.local/O=IAS PC/C=RU"
  chmod 600 "$CERT_DIR/ias.key"
  echo "[nginx] self-signed certificate generated"
fi
