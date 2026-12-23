"""Web server of the dashboard.

Run: python -m dashboard.server          with TwinCAT
     python -m dashboard.server --copy   with the Python copy of the PLC
Then open http://localhost:8060
"""

import argparse
import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit

import uvicorn
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from dashboard.runner import SPEEDS, Runner
from dashboard.snapshot import year_results
from live.scenarios import SCENARIOS

STATIC = Path(__file__).parent / "static"
SEND_EVERY_S = 0.25


def create_app(runner):
    @asynccontextmanager
    async def lifespan(app):
        runner.start()
        yield
        runner.stop()

    app = FastAPI(lifespan=lifespan)
    # Only pages of this computer may control the plant.
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])

    @app.get("/api/info")
    def info():
        """Things that do not change while the server runs."""
        return {
            "scenarios": [{"name": name, "title": s.title} for name, s in SCENARIOS.items()],
            "speeds": SPEEDS,
            "year": year_results(),
        }

    @app.websocket("/ws")
    async def live(socket: WebSocket):
        origin = socket.headers.get("origin")
        if origin and urlsplit(origin).netloc != socket.headers.get("host"):
            await socket.close(code=1008)       # another web page tries to connect
            return
        await socket.accept()
        sender = asyncio.create_task(send_snapshots(socket))
        try:
            while True:
                message = await socket.receive_json()
                if isinstance(message, dict):
                    runner.order(message)
        except (WebSocketDisconnect, ValueError):
            pass
        finally:
            sender.cancel()

    async def send_snapshots(socket):
        sent = None
        while True:
            if runner.latest is not sent:
                sent = runner.latest
                await socket.send_json(sent)
            await asyncio.sleep(SEND_EVERY_S)

    app.mount("/", StaticFiles(directory=STATIC, html=True))
    return app


def main():
    parser = argparse.ArgumentParser(description="Dashboard of the cooling plant")
    parser.add_argument("--copy", action="store_true", help="Python copy instead of TwinCAT")
    parser.add_argument("--port", type=int, default=8060)
    # Only reachable from this computer, because there is no login. Docker needs
    # 0.0.0.0 inside the container, compose.yaml then limits it to this computer.
    parser.add_argument("--host", default="127.0.0.1")
    args = parser.parse_args()
    uvicorn.run(create_app(Runner(args.copy)), host=args.host, port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
