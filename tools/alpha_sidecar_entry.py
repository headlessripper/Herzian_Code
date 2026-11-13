"""Entry point of the packaged backend (AlphaVectis.exe, Alpha Code's mind and harness): `python -m Alpha_Code serve`, frozen.

The desktop app starts it at launch and stops it on exit. Run without arguments it serves on the default port."""
import os
import sys

if getattr(sys, "frozen", False):
    # No torch in the package: memories are embedded by the numpy MiniLM runner over the bundled model folder.
    os.environ.setdefault("ALPHA_EMBED_BACKEND", "numpy")

from Alpha_Code.__main__ import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:] or ["serve"]))
