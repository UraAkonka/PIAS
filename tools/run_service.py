# Starts a single service on Windows with SelectorEventLoop (psycopg async needs it).
# Usage: python tools\run_service.py <service> <port>
import asyncio
import importlib
import os
import selectors
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))) + "/common")

from uvicorn import Config, Server  # noqa: E402


def main() -> None:
    name = sys.argv[1]
    port = int(sys.argv[2]) if len(sys.argv) > 2 else 8000
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    asgi = importlib.import_module(f"{name}.asgi")
    loop = asyncio.SelectorEventLoop(selectors.SelectSelector())
    asyncio.set_event_loop(loop)
    config = Config(asgi.app, host="127.0.0.1", port=port, proxy_headers=True, loop="asyncio", log_level="info")
    server = Server(config)
    loop.run_until_complete(server.serve())


if __name__ == "__main__":
    main()
