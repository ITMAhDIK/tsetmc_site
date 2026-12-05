from pathlib import Path


def test_phase3_ingestion_only_enqueues_and_never_reconstructs_inline():
    source=Path("analytics_service/ingestion.py").read_text()
    assert "analytics_reconstruction_jobs" in source
    assert "reconstruct_identity_session" not in source
    assert "analytics_service.timeline" not in source


def test_phase3_timeline_api_is_user_scoped_and_payload_minimized():
    source=Path("analytics_service/api.py").read_text()
    assert "WHERE id=%s AND user_id=%s" in source
    assert '"metadata":row' not in source
    assert '"page_path":row' not in source
    assert 'analytics.user_timeline.read' in source


def test_phase3_worker_uses_durable_jobs_and_skip_locked_claiming():
    source=Path("analytics_service/timeline.py").read_text()
    assert "SKIP LOCKED" in source
    assert "generation" in source
    assert "analytics_reconstruction_checkpoints" in source
