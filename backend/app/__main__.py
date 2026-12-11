"""Local single-worker startup: python -m app."""

import uvicorn


def main():
    uvicorn.run(
        "app.main:app",
        host="127.0.0.1",
        port=8000,
        workers=1,
        proxy_headers=False,
        loop="app.runtime:create_event_loop",
    )


if __name__ == "__main__":
    main()
