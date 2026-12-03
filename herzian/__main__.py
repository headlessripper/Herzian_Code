"""python -m herzian serve [--host H] [--port P]"""
from __future__ import annotations

import argparse
import logging
import sys


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m herzian")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("serve", help="run the sidecar the desktop app connects to")
    s.add_argument("--host", default=None)
    s.add_argument("--port", type=int, default=None)
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    from .logsafe import install
    install()                                   # no API keys in the log
    from .server.app import HOST, PORT, serve
    serve(a.host or HOST, a.port or PORT)
    return 0


if __name__ == "__main__":
    sys.exit(main())
