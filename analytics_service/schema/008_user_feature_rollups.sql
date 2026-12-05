-- Phase 6: longitudinal user rollups built from replaceable session contributions.
CREATE TABLE analytics_user_feature_jobs (
    user_id UUID PRIMARY KEY,
    requested_generation BIGINT NOT NULL DEFAULT 1 CHECK (requested_generation > 0),
    completed_generation BIGINT NOT NULL DEFAULT 0 CHECK (completed_generation >= 0),
    status VARCHAR(16) NOT NULL DEFAULT 'pending'
      CHECK (status IN ('pending','running','failed','cancelled')),
    attempts INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    available_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    lease_owner VARCHAR(120),
    lease_expires_at TIMESTAMPTZ,
    last_error_code VARCHAR(64),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (completed_generation <= requested_generation)
);
CREATE INDEX idx_analytics_user_feature_jobs_ready
 ON analytics_user_feature_jobs(status,available_at,user_id)
 WHERE status IN ('pending','running');
CREATE TABLE analytics_user_feature_contributions (
    analytics_session_id UUID PRIMARY KEY
      REFERENCES analytics_sessions(id) ON DELETE CASCADE,
    user_id UUID NOT NULL,
    session_started_at TIMESTAMPTZ NOT NULL,
    session_last_activity_at TIMESTAMPTZ NOT NULL,
    source_timeline_generation BIGINT NOT NULL CHECK (source_timeline_generation > 0),
    source_friction_generation BIGINT NOT NULL DEFAULT 0 CHECK (source_friction_generation >= 0),
    event_count BIGINT NOT NULL CHECK (event_count >= 0),
    page_keys TEXT[] NOT NULL DEFAULT '{}'::text[],
    tab_keys TEXT[] NOT NULL DEFAULT '{}'::text[],
    panel_keys TEXT[] NOT NULL DEFAULT '{}'::text[],
    feature_view_count BIGINT NOT NULL DEFAULT 0 CHECK (feature_view_count >= 0),
    interaction_count BIGINT NOT NULL DEFAULT 0 CHECK (interaction_count >= 0),
    repeated_click_candidate_count BIGINT NOT NULL DEFAULT 0 CHECK (repeated_click_candidate_count >= 0),
    friction_available BOOLEAN NOT NULL DEFAULT FALSE,
    quality_status VARCHAR(16) NOT NULL DEFAULT 'partial'
      CHECK (quality_status IN ('valid','partial','unknown')),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX idx_analytics_user_feature_contributions_user_time
 ON analytics_user_feature_contributions(user_id,session_started_at,analytics_session_id);
CREATE INDEX idx_analytics_user_feature_contributions_user_generation
 ON analytics_user_feature_contributions(user_id,source_timeline_generation,source_friction_generation);
