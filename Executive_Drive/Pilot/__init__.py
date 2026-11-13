"""Alpha's own browser (pilot.py): a real Edge or Chrome window it drives to search and read the web."""
from .pilot import Pilot, PilotError, find_browser, http_search

__all__ = ["Pilot", "PilotError", "find_browser", "http_search"]
