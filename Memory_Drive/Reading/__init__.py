"""Phase 8a: Alpha reads documents and keeps what it learns."""
from .grounder import GroundResult, Grounder
from .library import ReadingLedger
from .reading import ReadingOrgan
from .sources import LibrarySource, Source, SourceItem

__all__ = ["GroundResult", "Grounder", "LibrarySource", "ReadingLedger", "ReadingOrgan",
           "Source", "SourceItem"]
