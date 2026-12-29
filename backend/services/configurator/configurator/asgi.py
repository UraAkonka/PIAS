import asyncio
import selectors

from uvicorn import Config, Server

from configurator.main import create_app

app = create_app()

if __name__ == "__main__":
    # Windows: psycopg async requires SelectorEventLoop instead of ProactorEventLoop
    loop = asyncio.SelectorEventLoop(selectors.SelectSelector())
    asyncio.set_event_loop(loop)
    config = Config(app, host="127.0.0.1", port=8004, proxy_headers=True, loop="asyncio")
    server = Server(config)
    loop.run_until_complete(server.serve())