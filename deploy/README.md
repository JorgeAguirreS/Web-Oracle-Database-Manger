# Deployment and recovery

## Current deployment: public HTTPS, acceptance incomplete

See [PUBLIC_DEPLOYMENT.md](PUBLIC_DEPLOYMENT.md) for the current verified public URL,
approved NSG changes, trusted IP certificate, successful renewal simulation,
resource readings and remaining acceptance work. The sections below retain the
initial private-staging installation history and general maintenance procedures.

## Initial private staging, 2026-12-13 (historical)

Batch 4 is **partially deployed**, not complete. The application is installed on the
existing Ubuntu 24.04 ARM64 VPS. No public application URL is enabled. The only new
listeners are `127.0.0.1:8000` (API) and `127.0.0.1:8443` (Nginx HTTPS).
Oracle remains at its existing `127.0.0.1:1521/FREEPDB1` endpoint. SSH and Docker
were not restarted. No database writes or Oracle configuration changes occurred.

The staging certificate is self-signed for `localhost`, expires after 30 days,
and is explicitly trusted only by the smoke-check client. It is **not** a publicly
trusted certificate and no renewal is installed for it. Do not bypass browser
warnings or expose this staging configuration publicly.

Azure metadata identifies VM `vm-base-de-datos`, resource group `rg-base-de-datos`,
region `westus2`. After the operator installed Azure CLI and authenticated, read-only
inspection confirmed the enabled Azure for Students subscription, NIC
`vm-base-de-datos852`, NSG `vm-base-de-datos-nsg`, no subnet NSG, and static Standard
IPv4 resource `vm-base-de-datos-ip`. There is no public-IP DNS label. At the initial
inspection, public 80/443 were denied; the two approved rules have since been applied
as recorded in [AZURE_NETWORK_PROPOSAL.md](AZURE_NETWORK_PROPOSAL.md). No suitable
existing public domain/certificate configuration was found; public IP TLS has now
been issued and verified as documented in the current report.

## Files and processes

- `/opt/oracle-manager/releases/20261213-staging`: initial production-only bundle,
  locally built static assets and ARM64 virtual environment.
- `/opt/oracle-manager/current`: release symlink; application code is root-owned.
- `/etc/oracle-manager/production.env`: root/service-group configuration, mode 640.
- `/var/lib/oracle-manager`: service-owned mode 700 persistent profiles, outside releases.
- `/etc/systemd/system/oracle-manager.service`: unprivileged `oracle-manager` account,
  one worker, restart-on-failure, 128 MiB MemoryHigh / 192 MiB MemoryMax, 32 tasks.
- `/etc/nginx/conf.d/oracle-manager.conf`: private HTTPS SPA/API proxy. Initial unused
  default site was moved to `/etc/nginx/default-site.disabled` before Nginx started.
- `/etc/oracle-manager/staging.crt` and `staging.key`: private staging TLS; key mode 600.

Installed OS packages: nginx, nginx-common, python3-venv, python3.12-venv,
python3-pip-whl and python3-setuptools-whl. No OS packages were upgraded. Nginx was
masked during installation to prevent its default public HTTP listener starting.
The package manager refreshed its standard UFW application profiles; UFW remains
inactive, and no inbound allow/deny rule was added by this deployment.

The application environment uses production mode, secure cookies, exact origin
`https://localhost:8443`, two sessions, one concurrent login, 20-second connect and
30-second query deadlines. Proxy timeout 130 seconds exceeds the configured
124-second login and 68-second request budgets. Passwords are never in this file.
Local Windows `.env` was not changed.

Nginx overwrites forwarded client IP/protocol headers, clears `Forwarded`, and
Uvicorn trusts only `127.0.0.1`. Access logs omit URLs, arguments and headers;
Uvicorn access logs are disabled. Secure cookies, Origin/CSRF and session-binding
checks remain enabled. CSP, frame denial, no-referrer and MIME-sniffing protection
are configured. Do not configure another untrusted proxy to reach the API.

## Checks and secure Oracle verification

On the VPS:

```sh
sudo -u oracle-manager /opt/oracle-manager/current/venv/bin/python /opt/oracle-manager/current/deploy/verify.py --cafile /etc/oracle-manager/staging.crt
sudo -u oracle-manager /opt/oracle-manager/current/venv/bin/python /opt/oracle-manager/current/deploy/verify.py --cafile /etc/oracle-manager/staging.crt --login
```

The second command prompts for an authorized username and hidden password. It
checks real authentication, secure cookies, identity, bounded table browsing,
SELECT, all catalog categories, profile listing and logout, without database
writes. It does not prove profile mutation/switching, downloads, DDL export or
native-browser behavior. Never include passwords in arguments or paste them into chat.

Completed here: ARM64 wheel installation/pip dependency check, Nginx syntax,
systemd unit verification, HTTPS validation with the pinned staging certificate,
React document, health/config, anonymous API rejection and untrusted Origin
rejection. Smoke checks passed before and after an application-service restart.
Those were the initial staging results. Public HTTPS and renewal are now directly
verified, and the operator reported successful authenticated production checks.
Native browser and representative authenticated-load acceptance remain pending;
see `PUBLIC_DEPLOYMENT.md` for the current verification boundaries.

Local regression results are recorded in the project plan. Earlier Batch 1–3
live tests do not count as production verification. No write-enabled tests were
run during Batch 4; those require separate authorization.

## Resource observations

Before installation: 950 MiB RAM, 347 MiB available, 1,197 MiB of 2,047 MiB swap
used; load 0.14/0.28/0.24; disk 14 GiB used / 15 GiB available, 7% inode use.
Oracle container: approximately 486 MiB and 1.36% CPU. Short vmstat samples showed
intermittent swap activity, including a 3,160 KiB/s swap-in burst; this was not a
stable load benchmark.

After startup/restart smoke checks: 445 MiB available RAM, 1,337 MiB swap used.
API initially about 40–46 MiB; Nginx about 3–4 MiB. Increased swap and changing
Oracle residency prevent attributing total host memory changes solely to this app.
Measure again during authenticated queries before approving production capacity.
No resource resizing, Oracle tuning or container changes are authorized here.

```sh
free -m
vmstat 2 15
df -h /
sudo docker stats --no-stream oracle-bd2
sudo systemctl show oracle-manager nginx -p MemoryCurrent -p NRestarts
```

## Lifecycle, backup, redeployment and rollback

```sh
sudo systemctl status oracle-manager nginx --no-pager
sudo journalctl -u oracle-manager -n 100 --no-pager
sudo tail -n 100 /var/log/nginx/oracle-manager-access.log
sudo systemctl restart oracle-manager
sudo nginx -t && sudo systemctl reload nginx
```

Restart ends all sessions and rolls back uncommitted work; coordinate with users.
Saved profiles persist. Back up `/etc/oracle-manager`, the app's Nginx/service
files and `/var/lib/oracle-manager` to restricted storage; stop only the API during
profile backup for a consistent copy, then start it. Backups can contain TLS keys
and private profile metadata: never commit or upload them publicly. This is not an
Oracle backup procedure.

Build on Windows with `powershell -File deploy/build-release.ps1`. Inspect
`tar -tzf deploy/release.tar.gz`; it must contain no `.env`, keys, node_modules or
development venv. Transfer with SCP using the existing verified SSH key and host.
On the VPS create a **new** `/opt/oracle-manager/releases/RELEASE_ID` directory,
extract the archive there, then run:

```sh
sudo sh /opt/oracle-manager/releases/RELEASE_ID/deploy/install-release.sh /opt/oracle-manager/releases/RELEASE_ID
```

The installer preserves existing production configuration and profile storage,
backs up app configurations, records the previous release and switches the symlink.
Run the smoke check immediately; automatic rollback is not implemented. For rollback,
read `/etc/oracle-manager/previous-release`, verify that it points to the intended
existing release, then replace `/opt/oracle-manager/current` with that symlink and
restart only `oracle-manager`. Restore matching service/config backups if changed,
run `systemctl daemon-reload` and `nginx -t`, and smoke-test again. The first deployment
has no previous release; stop the API and Nginx to withdraw staging. Never delete
Oracle data or reset profiles as a rollback shortcut.

## Public HTTPS prerequisites (completed)

General public HTTPS approval, authenticated Azure inspection and explicit approval
of both NSG rules are complete. The two rules were applied and checked. Certificate
issuance and renewal simulation succeeded; see the current public deployment report.
The proposed public configuration is TCP 80 for ACME HTTP-01 validation/HTTPS
redirect only and TCP 443 for the application, keeping SSH intact and 1521/8000
localhost-only. Do not add NSG rules until their actual IDs/priorities are inspected.
Azure CLI is installed and authenticated locally; no Azure password/token is
supplied to the application or committed. An already-running terminal may need
the absolute `C:\Program Files\Microsoft SDKs\Azure\CLI2\wbin\az.cmd` path until
its PATH is refreshed.

Discover actual resources with `az vm show -g rg-base-de-datos -n vm-base-de-datos -d`,
then inspect its NIC, attached NSG, effective security rules and public IP allocation.
Do not infer NSG names from the VM name. Verify that the public address is stable.

If no suitable domain is available, Let's Encrypt supports short-lived IP
certificates. Its [Certbot guidance](https://letsencrypt.org/2026/03/11/shorter-certs-certbot)
requires Certbot 5.4+ for webroot/IP support. After approval, test ACME staging first,
then request a production certificate using `--preferred-profile shortlived`,
`--ip-address` and an isolated webroot. Install a renewal timer plus a successful-renewal
`nginx -t && systemctl reload nginx` hook; verify `renew --dry-run` and monitor expiry.
These certificates last roughly six days, so failed renewal cannot wait weeks.

Before public access, replace the private certificate/listen/server_name and exact
ALLOWED_ORIGINS together, add HTTP challenge/redirect handling, validate TLS from
outside the VPS, and run authenticated/read-only and native-browser acceptance.
The current public deployment report records certificate and renewal verification.

## University demonstration

After production verification: log in; inspect a table, filter and page records;
browse a view and a stored program; run `SELECT 1 FROM dual`; inspect/export a
supported object's DDL; export bounded CSV; demonstrate private profiles and
transaction protections; log out and show anonymous API rejection. Use desktop
and mobile widths and verify dialogs, scrolling, highlighting and actual downloads.
Demonstrate writes only with separately authorized disposable objects. Explain
Oracle DDL implicit commits, dictionary permissions, bounded previews and unsupported
DDL types. Report private staging separately from public production readiness.
