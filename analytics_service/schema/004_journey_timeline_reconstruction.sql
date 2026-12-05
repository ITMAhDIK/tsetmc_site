-- Phase 3: durable asynchronous journey reconstruction projections.
-- Raw analytics_events remain authoritative and are never rewritten.
CREATE TABLE analytics_reconstruction_jobs (
 id BIGSERIAL PRIMARY KEY, user_id UUID NOT NULL, identity_session_id UUID NOT NULL,
 generation BIGINT NOT NULL DEFAULT 1 CHECK(generation>0),
 status VARCHAR(16) NOT NULL DEFAULT 'pending' CHECK(status IN('pending','running','completed','failed')),
 attempts INTEGER NOT NULL DEFAULT 0 CHECK(attempts>=0), available_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 lease_owner VARCHAR(120), lease_expires_at TIMESTAMPTZ, last_error_code VARCHAR(64),
 created_at TIMESTAMPTZ NOT NULL DEFAULT now(), updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 UNIQUE(user_id,identity_session_id)
);
CREATE INDEX idx_analytics_reconstruction_jobs_ready
 ON analytics_reconstruction_jobs(status,available_at,id) WHERE status IN('pending','running');
CREATE TABLE analytics_sessions (
 id UUID PRIMARY KEY,user_id UUID NOT NULL,identity_session_id UUID NOT NULL,
 started_at TIMESTAMPTZ NOT NULL,last_activity_at TIMESTAMPTZ NOT NULL,ended_at TIMESTAMPTZ,
 session_status VARCHAR(24) NOT NULL DEFAULT 'open_unknown'
  CHECK(session_status IN('open_unknown','ended_observed','ended_inferred')),
 session_policy_version VARCHAR(80) NOT NULL,
 reconstruction_status VARCHAR(32) NOT NULL
  CHECK(reconstruction_status IN('trusted','best_effort','incomplete','legacy_unavailable')),
 reconstruction_version VARCHAR(40) NOT NULL,event_count INTEGER NOT NULL CHECK(event_count>=0),
 created_at TIMESTAMPTZ NOT NULL DEFAULT now(),updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 UNIQUE(user_id,identity_session_id)
);
CREATE INDEX idx_analytics_sessions_user_started ON analytics_sessions(user_id,started_at DESC,id);
CREATE TABLE analytics_client_instances (
 analytics_session_id UUID NOT NULL REFERENCES analytics_sessions(id) ON DELETE CASCADE,
 client_instance_id UUID NOT NULL,first_seen_at TIMESTAMPTZ NOT NULL,last_seen_at TIMESTAMPTZ NOT NULL,
 event_count INTEGER NOT NULL CHECK(event_count>0),
 chronology_quality VARCHAR(32) NOT NULL
  CHECK(chronology_quality IN('trusted','best_effort','clock_skew_suspect','incomplete')),
 PRIMARY KEY(analytics_session_id,client_instance_id)
);
CREATE TABLE analytics_navigations (
 analytics_session_id UUID NOT NULL REFERENCES analytics_sessions(id) ON DELETE CASCADE,
 navigation_id UUID NOT NULL,page_key VARCHAR(80),started_at TIMESTAMPTZ NOT NULL,ended_at TIMESTAMPTZ,
 navigation_source VARCHAR(24) NOT NULL DEFAULT 'unknown'
  CHECK(navigation_source IN('unknown','user_action','system_action','initial_activation','restoration')),
 chronology_status VARCHAR(32) NOT NULL,reconstruction_version VARCHAR(40) NOT NULL,
 PRIMARY KEY(analytics_session_id,navigation_id)
);
CREATE TABLE analytics_interactions (
 analytics_session_id UUID NOT NULL REFERENCES analytics_sessions(id) ON DELETE CASCADE,
 interaction_id UUID NOT NULL,client_instance_id UUID,navigation_id UUID,primary_event_id UUID,
 started_at TIMESTAMPTZ NOT NULL,completed_at TIMESTAMPTZ,interaction_type VARCHAR(64) NOT NULL,
 outcome_status VARCHAR(24) NOT NULL CHECK(outcome_status IN('success','failure','cancelled','incomplete','unknown')),
 reconstruction_status VARCHAR(32) NOT NULL,reconstruction_version VARCHAR(40) NOT NULL,
 PRIMARY KEY(analytics_session_id,interaction_id)
);
CREATE INDEX idx_analytics_interactions_navigation
 ON analytics_interactions(analytics_session_id,navigation_id,started_at);
CREATE TABLE analytics_timeline_entries (
 id BIGSERIAL PRIMARY KEY,analytics_session_id UUID NOT NULL REFERENCES analytics_sessions(id) ON DELETE CASCADE,
 source_event_id UUID NOT NULL UNIQUE REFERENCES analytics_events(id) ON DELETE CASCADE,
 user_id UUID NOT NULL,identity_session_id UUID NOT NULL,client_instance_id UUID,
 navigation_id UUID,interaction_id UUID,event_name VARCHAR(64) NOT NULL,
 page_key VARCHAR(80),tab_key VARCHAR(80),panel_key VARCHAR(80),target_id VARCHAR(80),
 scroll_container_id VARCHAR(80),effective_event_time TIMESTAMPTZ NOT NULL,received_at TIMESTAMPTZ NOT NULL,
 event_order BIGINT NOT NULL,client_sequence BIGINT,timeline_position BIGINT NOT NULL CHECK(timeline_position>0),
 chronology_status VARCHAR(32) NOT NULL
  CHECK(chronology_status IN('trusted','best_effort','ambiguous','incomplete','legacy_unavailable','clock_skew_suspect')),
 sequence_gap_before BOOLEAN NOT NULL DEFAULT FALSE,description_code VARCHAR(64) NOT NULL,
 reconstruction_version VARCHAR(40) NOT NULL,entry_status VARCHAR(24) NOT NULL DEFAULT 'observed'
  CHECK(entry_status IN('observed','legacy','incomplete')),
 UNIQUE(analytics_session_id,timeline_position)
);
CREATE INDEX idx_analytics_timeline_session_position ON analytics_timeline_entries(analytics_session_id,timeline_position);
CREATE INDEX idx_analytics_timeline_user_time ON analytics_timeline_entries(user_id,effective_event_time DESC,event_order DESC);
CREATE INDEX idx_analytics_timeline_navigation ON analytics_timeline_entries(analytics_session_id,navigation_id,timeline_position) WHERE navigation_id IS NOT NULL;
CREATE INDEX idx_analytics_timeline_interaction ON analytics_timeline_entries(analytics_session_id,interaction_id,timeline_position) WHERE interaction_id IS NOT NULL;
CREATE TABLE analytics_reconstruction_checkpoints (
 user_id UUID NOT NULL,identity_session_id UUID NOT NULL,processed_generation BIGINT NOT NULL CHECK(processed_generation>=0),
 last_event_order BIGINT,reconstruction_version VARCHAR(40) NOT NULL,processed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 PRIMARY KEY(user_id,identity_session_id)
);
