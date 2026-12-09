from __future__ import annotations

from typing import Iterable

from ..api import calculate_sector_indices, calculate_sector_price_indices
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
    *,
    blocked_series: Iterable[str] = (),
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
        for code in blocked_series:
            connection.execute(
                "UPDATE sector_indices SET status='blocked', updated_at=CURRENT_TIMESTAMP WHERE index_id=?",
                (f"sector:{next(iter(result.values())).definition.group_code}:{code}",),
            )
        connection.commit()
    except BaseException:
        connection.rollback()
        raise


def run_loaded_calculation(
    inputs: LoadedIndexInputs,
    index_repository: IndexRepository,
    constituent_repository: ConstituentRepository,
) -> dict[str, IndexSeries]:
    """Persist the available series atomically; incomplete Total Return is marked blocked."""
    result = calculate_loaded_indices(inputs)
    expected = {"sector_cap_price", "sector_equal_price"}
    if inputs.total_return_ready:
        expected.update({"sector_cap_total_return", "sector_equal_total_return"})
    if set(result) != expected:
        raise ValueError("calculation output does not match its certified series availability")
    blocked = () if inputs.total_return_ready else (
        "sector_cap_total_return", "sector_equal_total_return"
    )
    _persist_complete_bundle(
        result, index_repository, constituent_repository, blocked_series=blocked
    )
    return result


def run_daily_calculation(
    group_code: str,
    observations: Iterable[DailyObservation],
    constituents: Iterable[Constituent],
    actions: Iterable[CorporateAction],
    repository: IndexRepository,
    constituent_repository: ConstituentRepository | None = None,
    *,
    total_return_history_ready: bool = False,
) -> dict[str, IndexSeries]:
    """Recalculate from the common base date through the latest session.

    The engine is path-based and does not persist portfolio weights/state sufficient
    for a one-day incremental update. Therefore callers must supply the complete
    history from the common base date. When a constituent repository is supplied,
    the available series and their weight snapshots are replaced atomically. Total Return is omitted unless complete verified dividend history is explicitly certified.
    """
    observation_rows = tuple(observations)
    if not observation_rows:
        raise ValueError("daily calculation requires complete non-empty history from the common base date")
    if total_return_history_ready:
        result = calculate_sector_indices(
            group_code, observation_rows, tuple(constituents), tuple(actions)
        )
    else:
        price_actions = tuple(
            action for action in actions
            if action.action_type.value != "cash_dividend"
        )
        result = calculate_sector_price_indices(
            group_code, observation_rows, tuple(constituents), price_actions
        )
    if any(not series.points for series in result.values()):
        raise ValueError("refusing to replace stored indices with empty calculation output")
    if constituent_repository is not None:
        blocked = () if total_return_history_ready else (
            "sector_cap_total_return", "sector_equal_total_return"
        )
        _persist_complete_bundle(
            result, repository, constituent_repository, blocked_series=blocked
        )
    else:
        for series in result.values():
            repository.replace_series(series)
        if not total_return_history_ready:
            with repository.connection:
                for code in ("sector_cap_total_return", "sector_equal_total_return"):
                    repository.connection.execute(
                        "UPDATE sector_indices SET status='blocked', updated_at=CURRENT_TIMESTAMP WHERE index_id=?",
                        (f"sector:{group_code}:{code}",),
                    )
    return result
