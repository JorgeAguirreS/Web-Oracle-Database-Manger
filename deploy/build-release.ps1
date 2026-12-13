$ErrorActionPreference = 'Stop'
$deployRoot = Split-Path -Parent $PSScriptRoot
Push-Location $deployRoot
try {
    npm --prefix frontend run build
    if ($LASTEXITCODE -ne 0) { throw 'Frontend build failed' }
    & backend/.venv/Scripts/python.exe -m pip download --only-binary=:all: --platform manylinux2014_aarch64 --python-version 312 --implementation cp --abi cp312 -r backend/requirements.txt -d deploy/wheelhouse
    if ($LASTEXITCODE -ne 0) { throw 'ARM64 wheel download failed' }
    tar --exclude=__pycache__ --exclude=*.pyc -czf deploy/release.tar.gz backend/app backend/requirements.txt frontend/dist deploy/production.env.example deploy/oracle-manager.service deploy/nginx-staging.conf deploy/nginx-acme.conf.template deploy/nginx-http.conf.template deploy/nginx-public.conf.template deploy/activate-public.sh deploy/oracle-manager-renew.service deploy/oracle-manager-renew.timer deploy/renew-deploy-hook.sh deploy/certbot-requirements.txt deploy/install-release.sh deploy/verify.py deploy/wheelhouse
    if ($LASTEXITCODE -ne 0) { throw 'Release archive failed' }
    Get-FileHash deploy/release.tar.gz -Algorithm SHA256
} finally { Pop-Location }
