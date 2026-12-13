# Public deployment report — 2026-12-13

## Status

Public HTTPS is deployed at **https://20.114.41.39** and externally verified using
Windows curl and Python HTTPS clients with normal certificate trust. No insecure
certificate bypass was used. Batch 4 acceptance remains **incomplete** pending
authenticated Oracle, native-browser and representative authenticated-load checks.

Azure NSG `vm-base-de-datos-nsg` now contains only the two approved additions:

| Name | Priority | Protocol/port | Source | Destination |
|---|---:|---|---|---|
| OracleManager-HTTP-ACME | 330 | TCP 80 | Internet | 172.16.0.4/32 |
| OracleManager-HTTPS | 340 | TCP 443 | Internet | 172.16.0.4/32 |

Existing SSH and source-restricted legacy rules were preserved. The public IPv4
resource is static Standard. UFW remains inactive; no UFW rules were changed.
Nginx listens on public 80/443. Oracle/1521 and Uvicorn/8000 remain localhost-only;
external connection probes to both timed out. Private staging/8443 is no longer
listening. Docker and `oracle-bd2` were not restarted; the container still reports
four weeks of uptime. No database writes were performed.

## TLS and renewal

Certbot **5.4.0** runs in `/opt/oracle-manager-certbot`, isolated from the backend.
The installed dependency versions are recorded in `certbot-requirements.txt`.
Only binary wheels were installed; no new OS packages were needed for Certbot.
Both Let's Encrypt staging issuance and production issuance succeeded using the
`shortlived` profile and HTTP-01 webroot `/var/lib/oracle-manager-acme`.

The production certificate has IP SAN `20.114.41.39`, issuer **Let's Encrypt YE2**,
and validity **2026-12-13 16:30:16 UTC through 2026-12-20 08:30:15 UTC**. Production
files are `/etc/letsencrypt/live/oracle-manager/{cert,chain,fullchain,privkey}.pem`.
Private keys remain on the VPS. No account email was supplied; do not rely on email
expiry alerts. Certbot's DSA deprecation warning concerns an imported library API;
issuance, renewal and dependency checks succeeded.

`oracle-manager-renew.timer` checks at 00:00, 06:00, 12:00 and 18:00, with up to
15 minutes of jitter and persistent missed-run handling. Its oneshot service
executes `certbot renew --quiet --cert-name oracle-manager --no-random-sleep-on-renew`.
The timer supplies jitter, so Certbot's additional random sleep is disabled.
The root-owned executable hook `/etc/letsencrypt/renewal-hooks/deploy/oracle-manager`
runs `nginx -t` and reloads Nginx only after successful certificate renewal.

Verified: `renew --dry-run --run-deploy-hooks --no-random-sleep-on-renew` succeeded,
including the reload hook. The systemd service was invoked successfully, returned
`Result=success` / `ExecMainStatus=0`, and the enabled timer has a scheduled next
run. This proves configuration and simulated renewal, not a future unattended
renewal after the certificate becomes due. Monitor timer failures and certificate
expiry; no external alerting service is configured.

```sh
sudo systemctl list-timers oracle-manager-renew.timer
sudo journalctl -u oracle-manager-renew.service -n 100 --no-pager
sudo /opt/oracle-manager-certbot/bin/certbot certificates --cert-name oracle-manager
sudo /opt/oracle-manager-certbot/bin/certbot renew --cert-name oracle-manager --dry-run --run-deploy-hooks --no-random-sleep-on-renew
sudo openssl x509 -in /etc/letsencrypt/live/oracle-manager/cert.pem -noout -checkend 86400
```

## Configuration and verified protections

`ALLOWED_ORIGINS` is exactly `https://20.114.41.39`; production mode, secure cookies,
two-session limit, one concurrent login, CSRF and session binding remain enabled.
HTTP serves only ACME files or a fixed HTTPS redirect. It never serves the app/API.
HTTPS uses TLS 1.2/1.3, CSP, MIME-sniffing protection, frame denial, no-referrer and
HSTS. Unknown HTTPS Host values are rejected. Forwarded client IP and protocol
headers are overwritten by Nginx; Uvicorn trusts only the local proxy. Access logs
exclude URL/query/header values, and Uvicorn access logging stays disabled.

Public checks passed: certificate chain and IP identity, HTTP 308 redirect, React
HTML, health/config, anonymous API rejection and cross-origin mutation rejection.
The health response truthfully reports `oracle: not_checked`; it does not prove
database authentication. Nginx configuration and renewal units validate. Local
tests: **221 backend passed / 4 skipped**, **44 frontend passed / 3 skipped**;
Ruff lint/format, ESLint and production build passed. Live tests were not enabled.

## Resources

At this continuation's baseline: 950 MiB total RAM, 331 MiB available, 1,216 MiB
swap used. After TLS/renewal checks: approximately 461 MiB available, 1,338 MiB
swap used; API about 58 MiB, Nginx 4.7 MiB, Oracle container about 305 MiB / 1.13%
CPU. Disk remains 14 GiB used / 15 GiB available (49%). Short vmstat samples were
mostly 98–100% CPU idle but included a 2,484 KiB/s swap-in burst. These observations
are not authenticated-load capacity evidence; Oracle residency and swap vary.
API and Nginx automatic restart counts were zero. No Oracle tuning or resizing occurred.

## Repeat verification and remaining acceptance

From the repository root on Windows:

```powershell
.\backend\.venv\Scripts\python.exe deploy/verify.py --origin https://20.114.41.39
.\backend\.venv\Scripts\python.exe deploy/verify.py --origin https://20.114.41.39 --login
```

The login command accepts the password at a hidden prompt and performs read-only
checks. Share only PASS lines or sanitized errors. Production Oracle login/cookies,
table/catalog browsing, SELECT and logout are pending until this check succeeds.
DDL/export, profile management/switching, authenticated load, mobile/desktop layout,
SQL highlighting, dialogs, scrolling and actual clipboard/CSV/SQL downloads still
require acceptance testing. The browser tool reported no available browser and
the native computer-use pipe was unavailable; no native-browser check is claimed.
Do not run write-enabled tests without separate authorization.

## Reproduction and recovery

The public Nginx files are rendered from `nginx-public.conf.template` and
`nginx-http.conf.template`, replacing `__PUBLIC_HOST__` with the approved static IP.
`activate-public.sh` validates IP SAN, chain and remaining certificate lifetime,
backs up configuration, changes the exact Origin and Nginx files, and checks HTTPS.
It restores the previous configuration if activation fails. Initial activation
briefly returned 502 during API startup, then passed its retry and all external checks.

For a new server, install the separate Certbot venv from the pinned requirements;
render the fail-closed `nginx-acme.conf.template`, approve its network exposure,
test ACME staging in separate directories, then issue the production certificate.
Install the service/timer and deploy hook, run renewal simulation, and only then
run `sudo sh deploy/activate-public.sh APPROVED_IP TEMPLATE_DIRECTORY`.
Do not automatically recreate NSG rules on redeployment.

Pre-public configuration is retained in `/etc/oracle-manager/backups/pre-public`;
activation also saved a timestamped `public-*` backup. To withdraw the application,
stop `oracle-manager` and Nginx, or restore the pre-public Nginx/configuration and
reload/restart only those application services. Keep ACME challenge access if
maintaining the certificate. Never fall back to plaintext app serving. The exact
NSG deletion commands are in `AZURE_NETWORK_PROPOSAL.md`; do not change SSH.
Saved profiles remain in `/var/lib/oracle-manager`. Protect backups containing keys
and profiles. No rollback of database objects is part of application rollback.
