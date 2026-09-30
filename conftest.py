"""Test-suite isolation: tests always run on the code defaults, never on the
operator's .env (which can be edited freely without breaking the suite)."""
import os

os.environ["ALPHA_ENV_FILE"] = "none"
