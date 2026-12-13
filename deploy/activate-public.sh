#!/bin/sh
# Approved public HTTPS activation. Reverts to prior configuration on failure.
set -eu
host=${1:?Approved static IPv4 required}
templates=${2:?Directory containing nginx templates required}
python3 -c 'import ipaddress,sys; assert ipaddress.ip_address(sys.argv[1]).version == 4' "$host"
openssl x509 -in /etc/letsencrypt/live/oracle-manager/cert.pem -noout -checkip "$host"
openssl x509 -in /etc/letsencrypt/live/oracle-manager/cert.pem -noout -checkend 86400
openssl verify -CAfile /etc/ssl/certs/ca-certificates.crt -untrusted /etc/letsencrypt/live/oracle-manager/chain.pem /etc/letsencrypt/live/oracle-manager/cert.pem
backup=/etc/oracle-manager/backups/public-$(date -u +%Y%m%dT%H%M%SZ)
install -d -m 700 "$backup"
cp -p /etc/oracle-manager/production.env "$backup/production.env"
cp -p /etc/nginx/conf.d/oracle-manager.conf "$backup/nginx.conf"
cp -p /etc/nginx/conf.d/oracle-manager-acme.conf "$backup/acme.conf"
rollback() {
    cp -p "$backup/production.env" /etc/oracle-manager/production.env
    cp -p "$backup/nginx.conf" /etc/nginx/conf.d/oracle-manager.conf
    cp -p "$backup/acme.conf" /etc/nginx/conf.d/oracle-manager-acme.conf
    systemctl restart oracle-manager
    nginx -t && systemctl reload nginx
}
trap 'rollback' EXIT
sed -i "s|^ALLOWED_ORIGINS=.*|ALLOWED_ORIGINS=https://$host|" /etc/oracle-manager/production.env
sed "s/__PUBLIC_HOST__/$host/g" "$templates/nginx-public.conf.template" > /etc/nginx/conf.d/oracle-manager.conf
sed "s/__PUBLIC_HOST__/$host/g" "$templates/nginx-http.conf.template" > /etc/nginx/conf.d/oracle-manager-acme.conf
nginx -t
systemctl restart oracle-manager
systemctl reload nginx
curl --fail --silent --show-error --retry 5 --retry-connrefused --retry-delay 2 --resolve "$host:443:127.0.0.1" "https://$host/api/health"
trap - EXIT
