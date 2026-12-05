-- Phase 4: versioned loop projections derived only from Phase 3 timeline entries.
-- This migration is additive; it does not alter or rewrite Phase 3 timeline data.
CREATE TABLE analytics_loop_detection_jobs (
 id BIGSERIAL PRIMARY KEY,
 analytics_session_id UUID NOT NULL REFERENCES analytics_sessions(id) ON DELETE CASCADE,
 source_generation BIGINT NOT NULL CHECK(source_generation>0),
 status VARCHAR(16) NOT NULL DEFAULT 'pending'
   CHECK(status IN('pending','running','completed','failed')),
 attempts INTEGER NOT NULL DEFAULT 0 CHECK(attempts>=0),
 available_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 lease_owner VARCHAR(120), lease_expires_at TIMESTAMPTZ,
 last_error_code VARCHAR(64),
 created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 UNIQUE(analytics_session_id)
);
CREATE INDEX idx_analytics_loop_jobs_ready
 ON analytics_loop_detection_jobs(status,available_at,id)
 WHERE status IN('pending','running');

CREATE TABLE analytics_loop_detections (
 loop_id UUID PRIMARY KEY,
 analytics_session_id UUID NOT NULL REFERENCES analytics_sessions(id) ON DELETE CASCADE,
 pattern_hash CHAR(64) NOT NULL,
 canonical_pattern JSONB NOT NULL CHECK(jsonb_typeof(canonical_pattern)='array'),
 pattern_length SMALLINT NOT NULL CHECK(pattern_length>=2),
 occurrence_count INTEGER NOT NULL CHECK(occurrence_count>=2),
 first_observed_at TIMESTAMPTZ,
 last_observed_at TIMESTAMPTZ,
 total_elapsed_seconds DOUBLE PRECISION,
 average_cycle_duration_seconds DOUBLE PRECISION,
 minimum_cycle_duration_seconds DOUBLE PRECISION,
 maximum_cycle_duration_seconds DOUBLE PRECISION,
 duration_unavailable_reason VARCHAR(64),
 chronology_status VARCHAR(24) NOT NULL
   CHECK(chronology_status IN('trusted','ambiguous','incomplete','legacy_unavailable','clock_skew_suspect')),
 classification VARCHAR(24) NOT NULL
   CHECK(classification IN('candidate','confirmed','insufficient_evidence','ambiguous','incomplete','suppressed')),
 detection_algorithm_version VARCHAR(40) NOT NULL,
 normalization_version VARCHAR(40) NOT NULL,
 policy_version VARCHAR(40) NOT NULL,
 source_timeline_version VARCHAR(40) NOT NULL,
 source_generation BIGINT NOT NULL CHECK(source_generation>0),
 created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 UNIQUE(analytics_session_id,pattern_hash,detection_algorithm_version,policy_version,source_timeline_version)
);
CREATE INDEX idx_analytics_loops_session_classification
 ON analytics_loop_detections(analytics_session_id,classification,first_observed_at DESC,loop_id);

CREATE TABLE analytics_loop_occurrences (
 id BIGSERIAL PRIMARY KEY,
 loop_id UUID NOT NULL REFERENCES analytics_loop_detections(loop_id) ON DELETE CASCADE,
 occurrence_index INTEGER NOT NULL CHECK(occurrence_index>0),
 start_timeline_entry_id BIGINT NOT NULL REFERENCES analytics_timeline_entries(id) ON DELETE CASCADE,
 end_timeline_entry_id BIGINT NOT NULL REFERENCES analytics_timeline_entries(id) ON DELETE CASCADE,
 started_at TIMESTAMPTZ,
 ended_at TIMESTAMPTZ,
 UNIQUE(loop_id,occurrence_index)
);
CREATE TABLE analytics_loop_occurrence_entries (
 occurrence_id BIGINT NOT NULL REFERENCES analytics_loop_occurrences(id) ON DELETE CASCADE,
 timeline_entry_id BIGINT NOT NULL REFERENCES analytics_timeline_entries(id) ON DELETE CASCADE,
 position_in_occurrence SMALLINT NOT NULL CHECK(position_in_occurrence>0),
 PRIMARY KEY(occurrence_id,position_in_occurrence),
 UNIQUE(occurrence_id,timeline_entry_id)
);
CREATE INDEX idx_analytics_loop_occurrence_evidence
 ON analytics_loop_occurrence_entries(timeline_entry_id);
