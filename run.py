"""CLI entrypoint to launch the local pollenlocal HTTP server."""

from __future__ import annotations

import argparse
from pathlib import Path

from pollenlocal.server import PollenApp, create_server
from pollenlocal.store import CacheStore, DEFAULT_CACHE_PATH
from pollenlocal.traps import DEFAULT_TRAPS_PATH, TrapStore


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse CLI flags for host, port, cache DB, and trap store path."""
    parser = argparse.ArgumentParser(description="Run the pollenlocal HTTP server.")
    parser.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8765, help="Bind port (default: 8765)")
    parser.add_argument(
        "--cache-db",
        type=Path,
        default=DEFAULT_CACHE_PATH,
        help="Path to SQLite cache database",
    )
    parser.add_argument(
        "--traps-file",
        type=Path,
        default=DEFAULT_TRAPS_PATH,
        help="Path to local traps JSON store",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """Start the local server until interrupted."""
    args = parse_args(argv)
    cache = CacheStore(args.cache_db)
    traps = TrapStore(args.traps_file)
    app = PollenApp(cache=cache, traps=traps)
    server = create_server(host=args.host, port=args.port, app=app)
    print(f"pollenlocal listening on http://{args.host}:{args.port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        cache.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
