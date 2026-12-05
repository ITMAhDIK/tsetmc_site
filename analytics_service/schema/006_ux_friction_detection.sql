-- Phase 5: additive, versioned UX friction projections derived from consented Analytics evidence.
-- Raw events, Phase 3 timeline entries and Phase 4 loop detections remain read-only inputs.
CREATE TABLE analytics_friction_jobs (
    id BIGSERIAL PRIMARY KEY,
    analytics_session_id UUID NOT NULL REFERENCES analytics_sessions(id) ON DELETE CASCADE,
    source_timeline_generation BIGINT NOT NULL CHECK (source_timeline_generation > 0),
    source_loop_generation BIGINT CHECK (source_loop_generation IS NULL OR source_loop_generation > 0),
    status VARCHAR(16) NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending','running','completed','failed')),
    attempts INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    available_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    lease_owner VARCHAR(120),
    lease_expires_at TIMESTAMPTZ,
    last_error_code VARCHAR(64),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (analytics_session_id)
);
CREATE INDEX idx_analytics_friction_jobs_ready
    ON analytics_friction_jobs(status, available_at, id)
    WHERE status IN ('pending','running');

CREATE TABLE analytics_friction_findings (
    friction_id UUID PRIMARY KEY,
    analytics_session_id UUID NOT NULL REFERENCES analytics_sessions(id) ON DELETE CASCADE,
    finding_key CHAR(64) NOT NULL CHECK (finding_key ~ '^[0-9a-f]{64}$'),
    client_instance_id UUID NOT NULL,
    signal_code VARCHAR(64) NOT NULL CHECK (signal_code IN ('repeated_click_burst')),
    target_id VARCHAR(80) NOT NULL,
    classification VARCHAR(32) NOT NULL
        CHECK (classification IN ('candidate','probable','confirmed_technical_failure','ambiguous','incomplete','insufficient_evidence','suppressed')),
    severity VARCHAR(12) NOT NULL CHECK (severity IN ('low','medium','high','critical')),
    first_observed_at TIMESTAMPTZ NOT NULL,
    last_observed_at TIMESTAMPTZ NOT NULL,
    occurrence_count INTEGER NOT NULL CHECK (occurrence_count >= 3),
    evidence_count INTEGER NOT NULL CHECK (evidence_count >= occurrence_count),
    evidence_completeness VARCHAR(40) NOT NULL,
    detection_algorithm_version VARCHAR(40) NOT NULL,
    policy_version VARCHAR(40) NOT NULL,
    source_timeline_generation BIGINT NOT NULL CHECK (source_timeline_generation > 0),
    source_loop_generation BIGINT CHECK (source_loop_generation IS NULL OR source_loop_generation > 0),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (last_observed_at >= first_observed_at),
    UNIQUE (analytics_session_id, finding_key, detection_algorithm_version, policy_version, source_timeline_generation)
);
CREATE INDEX idx_analytics_friction_session_time
    ON analytics_friction_findings(analytics_session_id, first_observed_at DESC, friction_id);
CREATE INDEX idx_analytics_friction_signal_classification
    ON analytics_friction_findings(signal_code, classification, first_observed_at DESC);
CREATE INDEX idx_analytics_friction_target_time
    ON analytics_friction_findings(target_id, first_observed_at DESC);

CREATE TABLE analytics_friction_evidence (
    id BIGSERIAL PRIMARY KEY,
    friction_id UUID NOT NULL REFERENCES analytics_friction_findings(friction_id) ON DELETE CASCADE,
    evidence_type VARCHAR(12) NOT NULL CHECK (evidence_type IN ('event','loop')),
    timeline_entry_id BIGINT REFERENCES analytics_timeline_entries(id) ON DELETE CASCADE,
    loop_id UUID REFERENCES analytics_loop_detections(loop_id) ON DELETE CASCADE,
    evidence_position SMALLINT NOT NULL CHECK (evidence_position > 0),
    CHECK (
        (evidence_type='event' AND timeline_entry_id IS NOT NULL AND loop_id IS NULL)
        OR (evidence_type='loop' AND timeline_entry_id IS NULL AND loop_id IS NOT NULL)
    ),
    UNIQUE (friction_id, evidence_position)
);
CREATE INDEX idx_analytics_friction_evidence_timeline
    ON analytics_friction_evidence(timeline_entry_id) WHERE timeline_entry_id IS NOT NULL;
CREATE INDEX idx_analytics_friction_evidence_loop
    ON analytics_friction_evidence(loop_id) WHERE loop_id IS NOT NULL;
