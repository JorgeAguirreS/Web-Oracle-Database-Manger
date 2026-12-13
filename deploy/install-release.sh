#!/bin/sh
# Run as root from an extracted, locally built release. Never changes Oracle or networking.
set -eu
release=${1:?Absolute new release directory required}
case "$release" in /opt/oracle-manager/releases/*) ;; *) echo 'Invalid release root' >&2; exit 1;; esac
test "$(realpath "$release")" = "$release"
test -f "$release/backend/requirements.txt"
test -f "$release/frontend/dist/index.html"
test ! -e "$release/backend/.env"
id oracle-manager >/dev/null 2>&1 || useradd --system --home /var/lib/oracle-manager --shell /usr/sbin/nologin oracle-manager
install -d -m 700 -o oracle-manager -g oracle-manager /var/lib/oracle-manager
install -d -m 750 -o root -g oracle-manager /etc/oracle-manager
python3 -m venv "$release/venv"
"$release/venv/bin/python" -m pip install --no-index --no-cache-dir --find-links "$release/deploy/wheelhouse" -r "$release/backend/requirements.txt"
"$release/venv/bin/python" -m pip check
if test ! -f /etc/oracle-manager/production.env; then
    install -m 640 -o root -g oracle-manager "$release/deploy/production.env.example" /etc/oracle-manager/production.env
fi
if test -e /opt/oracle-manager/current; then
    readlink -f /opt/oracle-manager/current > /etc/oracle-manager/previous-release
fi
backup=/etc/oracle-manager/backups/$(date -u +%Y%m%dT%H%M%SZ)
install -d -m 700 "$backup"
cp -p /etc/oracle-manager/production.env "$backup/production.env"
if test -f /etc/systemd/system/oracle-manager.service; then
    cp -p /etc/systemd/system/oracle-manager.service "$backup/oracle-manager.service"
fi
if test -f /etc/nginx/conf.d/oracle-manager.conf; then
    cp -p /etc/nginx/conf.d/oracle-manager.conf "$backup/nginx.conf"
fi
ln -s "$release" /opt/oracle-manager/current.next
mv -Tf /opt/oracle-manager/current.next /opt/oracle-manager/current
install -m 644 "$release/deploy/oracle-manager.service" /etc/systemd/system/oracle-manager.service
systemctl daemon-reload
systemctl enable --now oracle-manager
systemctl restart oracle-manager
