from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware


async def test_forwarded_identity_only_accepted_from_local_nginx():
    seen = []

    async def app(scope, receive, send):
        seen.append((scope["client"][0], scope["scheme"]))

    middleware = ProxyHeadersMiddleware(app, trusted_hosts="127.0.0.1")
    for peer in ["127.0.0.1", "192.0.2.10"]:
        scope = {
            "type": "http",
            "client": (peer, 1234),
            "scheme": "http",
            "headers": [(b"x-forwarded-for", b"198.51.100.20"), (b"x-forwarded-proto", b"https")],
        }
        await middleware(scope, None, None)
    assert seen == [("198.51.100.20", "https"), ("192.0.2.10", "http")]
