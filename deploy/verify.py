"""Read-only HTTPS smoke checks; optional credentials are entered at hidden prompts."""

import argparse
import getpass
import http.cookiejar
import json
import ssl
import urllib.error
import urllib.request


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--origin", default="https://localhost:8443")
    parser.add_argument("--cafile")
    parser.add_argument("--login", action="store_true")
    args = parser.parse_args()
    assert args.origin.startswith("https://")
    cookies = http.cookiejar.CookieJar()
    client = urllib.request.build_opener(
        urllib.request.HTTPSHandler(context=ssl.create_default_context(cafile=args.cafile)),
        urllib.request.HTTPCookieProcessor(cookies),
    )
    token = None

    def request(path, body=None, expected=200, origin=None):
        headers = {"Origin": origin or args.origin}
        if token:
            headers.update({"X-CSRF-Token": token, "X-Session-Token": token})
        if body is not None:
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(
            args.origin + path,
            data=json.dumps(body).encode() if body is not None else None,
            headers=headers,
        )
        try:
            response = client.open(req, timeout=130)
        except urllib.error.HTTPError as exc:
            response = exc
        with response:
            assert response.status == expected, f"Unexpected HTTP status: {response.status}"
            raw = response.read()
            return json.loads(raw) if path.startswith("/api/") else raw

    assert b'<div id="root">' in request("/")
    assert request("/api/health")["oracle"] == "not_checked"
    assert request("/api/config")["destinations"]
    request("/api/tables", expected=401)
    request("/api/auth/login", {}, expected=403, origin="https://untrusted.invalid")
    print(
        "PASS: TLS validation, React, API configuration, anonymous protection and Origin rejection"
    )
    if not args.login:
        return
    username = input("Oracle username: ")
    password = getpass.getpass("Oracle password: ")
    try:
        result = request("/api/auth/login", {"username": username, "password": password})
        password = None
        token = result["csrf_token"]
        assert any(
            c.name.startswith("__Host-") and c.secure and c.has_nonstandard_attr("HttpOnly")
            for c in cookies
        )
        request("/api/auth/me")
        tables = request("/api/tables")["tables"]
        if tables:
            page = request("/api/tables/browse", {"name": tables[0], "limit": 50})
            assert len(page["preview"]["rows"]) <= 200
        result = request("/api/sql/execute", {"sql": "SELECT 1 FROM dual"})
        assert result["completed"]
        for kind in (
            "views",
            "packages",
            "procedures",
            "functions",
            "sequences",
            "triggers",
            "indexes",
            "tablespaces",
            "users",
        ):
            request("/api/catalog/" + kind)
        request("/api/profiles")
        print(
            "PASS: Oracle login, secure cookie, identity, browsing, SELECT, "
            "catalog and profile listing"
        )
    finally:
        password = None
        if token:
            request("/api/auth/logout", {})
    request("/api/tables", expected=401)
    print("PASS: logout and protected access rejection; no database writes performed")


if __name__ == "__main__":
    main()
