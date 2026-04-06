"""Entry point for the Gary daemon: python -m gary."""

from __future__ import annotations

import asyncio
import signal

from gary.daemon import GaryDaemon


async def run_daemon() -> None:
    """Create, start, and run the daemon until SIGTERM/SIGINT."""
    daemon = GaryDaemon()
    await daemon.start()

    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()

    def _signal_handler() -> None:
        stop_event.set()

    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, _signal_handler)

    try:
        await stop_event.wait()
    finally:
        await daemon.stop()


def main() -> None:
    """Run the daemon via asyncio.run."""
    asyncio.run(run_daemon())


if __name__ == "__main__":
    main()
