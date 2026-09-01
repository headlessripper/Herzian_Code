"""Cognition — Alpha's human cognitive core (Phase 1)."""

from .working_memory import WorkingMemory, Turn
from .episodic import EpisodicMemory, Episode
from .salience import SalienceGate, Salience
from .workspace import GlobalWorkspace
from .self_model import SelfModel, Confidence
from .user_model import UserModel
from .autobiography import Autobiography, Chapter
from .drives import DriveSystem, Impulse
from .intent import IntentGate, InhibitionControl, Intent, Verdict, route
from .imagination import Simulator, Prediction
from .actions import open_app, web_search, schedule_reminder, parse_delay
from .forgetting import ForgettingCurve
from .reconsolidation import Reconsolidator
from .procedural import ProceduralMemory
from .wandering import Wanderer, Dream
from .regulation import EmotionRegulator
from .memory_engine import MemoryController, MemoryHit

__all__ = [
    "WorkingMemory", "Turn",
    "EpisodicMemory", "Episode",
    "SalienceGate", "Salience",
    "GlobalWorkspace",
    "SelfModel", "Confidence", "UserModel", "Autobiography", "Chapter",
    "DriveSystem", "Impulse", "IntentGate", "InhibitionControl", "Intent", "Verdict", "route",
    "Simulator", "Prediction", "open_app", "web_search", "schedule_reminder", "parse_delay",
    "ForgettingCurve", "Reconsolidator", "ProceduralMemory",
    "Wanderer", "Dream", "EmotionRegulator",
    "MemoryController", "MemoryHit",
]
