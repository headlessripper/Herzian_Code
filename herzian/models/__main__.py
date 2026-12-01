"""python -m herzian.models status   — what serves each specialist role, and how well."""
from __future__ import annotations

import json
import sys


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if not argv or argv[0] != "status":
        print(__doc__)
        return 0
    from herzian.core.internal import CortexInternal, NoInternal
    from herzian.instruments.cortex import OpenAICortex
    from herzian.server.backend import _home
    from . import build_models

    def internal():
        c = OpenAICortex()
        return CortexInternal(c) if c.health() else NoInternal()
    print(json.dumps(build_models(_home(), internal=internal).status(), indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
