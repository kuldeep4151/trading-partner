"""Start the screens on http://127.0.0.1:8420

    python -m tradeguide.web            your data
    python -m tradeguide.web --sample   made-up sample data with controls to try every path
"""

from __future__ import annotations

import argparse
import sys

from ..settings import load_settings
from .server import HOST, Screens, make_server
from .session import SampleSession, live_app


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m tradeguide.web", description=__doc__.splitlines()[0])
    parser.add_argument("--sample", action="store_true", help="use the made-up sample data")
    parser.add_argument("--port", type=int, default=8420)
    args = parser.parse_args(argv)
    settings = load_settings()
    if args.sample:
        sample = SampleSession(settings)
        screens = Screens(sample.app, sample)
    else:
        screens = Screens(live_app(settings))
    server = make_server(screens, args.port)
    print(f"Screens on http://{HOST}:{args.port}  (simple view)  and  http://{HOST}:{args.port}/detail")
    print("SAMPLE DATA session." if args.sample else "Your data. No rule has passed its final test unless reports/final-test.json says so.")
    print("Press Ctrl+C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
