from pathlib import Path

import pytest

from tools.phase8_shadow_build import (
    ShadowBuildError,
    input_fingerprints,
    percentile,
    validate_output_targets,
)


def _model(tmp_path: Path) -> dict[str, str]:
    paths = {
        "phase4_graph_path": tmp_path / "phase4.sqlite",
        "feature_store_path": tmp_path / "features.sqlite",
        "phase5_report_path": tmp_path / "phase5.json",
    }
    for path in paths.values():
        path.write_bytes(b"immutable-input")
    return {key: str(path) for key, path in paths.items()}


def test_phase8_requires_all_core_inputs(tmp_path):
    with pytest.raises(ShadowBuildError, match="phase4_graph_path"):
        input_fingerprints({})


def test_phase8_fingerprints_sqlite_wal_shm_and_journal_companions(tmp_path):
    model = _model(tmp_path)
    wal = Path(model["phase4_graph_path"] + "-wal")
    shm = Path(model["phase4_graph_path"] + "-shm")
    wal.write_bytes(b"wal-before")
    shm.write_bytes(b"shm-before")

    before = input_fingerprints(model)
    assert before[str(wal)] != "<missing>"
    assert before[str(shm)] != "<missing>"
    assert before[str(Path(model["phase4_graph_path"] + "-journal"))] == "<missing>"

    wal.write_bytes(b"wal-after")
    after = input_fingerprints(model)
    assert before[str(wal)] != after[str(wal)]


def test_phase8_rejects_existing_shadow_output_instead_of_deleting_it(tmp_path):
    model = _model(tmp_path)
    output_dir = tmp_path / "shadow"
    output_dir.mkdir()
    existing = output_dir / "shadow-baseline-v1.sqlite"
    existing.write_bytes(b"do-not-delete")

    with pytest.raises(ShadowBuildError, match="already exists"):
        validate_output_targets([{"model_id": "baseline-v1", **model}], output_dir)
    assert existing.read_bytes() == b"do-not-delete"


def test_phase8_p95_uses_nearest_rank_for_small_samples():
    assert percentile([1.0, 100.0], 0.95) == 100.0
    assert percentile([1.0, 2.0, 3.0, 4.0], 0.50) == 2.0


def test_phase8_refuses_wal_without_shm_to_avoid_source_side_effects(tmp_path):
    model = _model(tmp_path)
    Path(model["phase4_graph_path"] + "-wal").write_bytes(b"wal-only")

    with pytest.raises(ShadowBuildError, match="no SHM companion"):
        input_fingerprints(model)
