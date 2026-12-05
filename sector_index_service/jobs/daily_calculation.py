from __future__ import annotations

from typing import Iterable

from ..api import calculate_sector_indices
from ..adapters.sqlite_adapter import LoadedIndexInputs, calculate_loaded_indices
from ..engine.index_calculator import DailyObservation
from ..models.constituent import Constituent
from ..models.corporate_action import CorporateAction
from ..models.index import IndexSeries
from ..repositories.constituent_repository import ConstituentRepository
from ..repositories.index_repository import IndexRepository


def _persist_complete_bundle(
    result: dict[str, IndexSeries],
    index_repository: IndexRepository,
    constituent_repository: ConstituentRepository,
) -> None:
    connection = index_repository.connection
    if constituent_repository.connection is not connection:
        raise ValueError("index and constituent repositories must share the same SQLite connection")
    # Explicit BEGIN makes the bundle atomic even for connections configured
    # with isolation_level=None (autocommit mode).
    if connection.in_transaction:
        raise ValueError("calculation persistence requires a connection with no active transaction")
    connection.execute("BEGIN IMMEDIATE")
    try:
        for series in result.values():
            storage_code = index_repository.storage_code(series.definition)
            connection.execute(
                "DELETE FROM sector_index_points WHERE index_code=?",
                (storage_code,),
            )
            connection.execute(
                "DELETE FROM sector_index_daily WHERE index_id=?",
                (storage_code,),
            )
            index_repository._write_series(series)
            constituent_repository._write_series_weights(series, replace=True)
        connection.commit()
    except BaseException:
        connection.rollback()
        raise


def run_loaded_calculation(
    inputs: LoadedIndexInputs,
    index_repository: IndexRepository,
    constituent_repository: ConstituentRepository,
) -> dict[str, IndexSeries]:
    """Phase 0/1/2 end-to-end calculation and atomic persistence entry point."""
    result = calculate_loaded_indices(inputs)
    expected = {
        "sector_cap_price",
        "sector_equal_price",
        "sector_cap_total_return",
        "sector_equal_total_return",
    }
    if set(result) != expected:
        raise ValueError("calculation did not produce the complete four-series bundle")
    _persist_complete_bundle(result, index_repository, constituent_repository)
    return result


def run_daily_calculation(
    group_code: str,
    observations: Iterable[DailyObservation],
    constituents: Iterable[Constituent],
    actions: Iterable[CorporateAction],
    repository: IndexRepository,
    constituent_repository: ConstituentRepository | None = None,
) -> dict[str, IndexSeries]:
    """Recalculate from the common base date through the latest session.

    The engine is path-based and does not persist portfolio weights/state sufficient
    for a one-day incremental update. Therefore callers must supply the complete
    history from the common base date. When a constituent repository is supplied,
    all four series and all their weight snapshots are replaced atomically.
    """
    observation_rows = tuple(observations)
    if not observation_rows:
        raise ValueError("daily calculation requires complete non-empty history from the common base date")
    result = calculate_sector_indices(
        group_code, observation_rows, tuple(constituents), tuple(actions)
    )
    if any(not series.points for series in result.values()):
        raise ValueError("refusing to replace stored indices with empty calculation output")
    if constituent_repository is not None:
        _persist_complete_bundle(result, repository, constituent_repository)
    else:
        for series in result.values():
            repository.replace_series(series)
    return result
