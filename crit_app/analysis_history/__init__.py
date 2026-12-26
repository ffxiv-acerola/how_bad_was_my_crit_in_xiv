"""Framework-independent analysis-history models and browser-store conversion."""

from .legacy import LegacyHistoryResult, read_legacy_history
from .models import AnalysisScope, Hierarchy, HistoryLibrary, HistoryRecord
from .records import build_player_history_record
from .storage import history_from_storage, history_to_storage

__all__ = [
    "AnalysisScope",
    "Hierarchy",
    "HistoryLibrary",
    "HistoryRecord",
    "LegacyHistoryResult",
    "history_from_storage",
    "history_to_storage",
    "build_player_history_record",
    "read_legacy_history",
]
