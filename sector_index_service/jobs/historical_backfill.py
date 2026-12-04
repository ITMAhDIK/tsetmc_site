"""Backward-compatible import for the Phase 3 checkpointed historical backfill.

The previous implementation recalculated and replaced complete histories on every run.
All historical backfills must now use the checkpointed daily runner.
"""

from .checkpointed_backfill import BackfillStateError, run_historical_backfill

__all__ = ["BackfillStateError", "run_historical_backfill"]
