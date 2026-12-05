-- Phase 6: versioned derived behavioral features. Additive only.
CREATE TABLE analytics_feature_definitions (
    feature_key VARCHAR(100) NOT NULL,
    definition_version INTEGER NOT NULL CHECK (definition_version > 0),
    feature_group VARCHAR(40) NOT NULL,
    entity_scope VARCHAR(16) NOT NULL CHECK (entity_scope IN ('session','user','feature','target','page','tab','panel')),
    data_type VARCHAR(16) NOT NULL CHECK (data_type IN ('integer','number','boolean','string','timestamp','object')),
    definition JSONB NOT NULL CHECK (jsonb_typeof(definition)='object'),
    algorithm_version VARCHAR(80) NOT NULL,
    source_schema_versions JSONB NOT NULL DEFAULT '{}'::jsonb CHECK (jsonb_typeof(source_schema_versions)='object'),
    introduced_at TIMESTAMPTZ NOT NULL,
    deprecated_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (feature_key,definition_version),
    CHECK (deprecated_at IS NULL OR deprecated_at >= introduced_at)
);
CREATE TABLE analytics_feature_jobs (
    id BIGSERIAL PRIMARY KEY,
    analytics_session_id UUID NOT NULL REFERENCES analytics_sessions(id) ON DELETE CASCADE,
    source_timeline_generation BIGINT NOT NULL CHECK (source_timeline_generation > 0),
    source_loop_generation BIGINT CHECK (source_loop_generation IS NULL OR source_loop_generation > 0),
    source_friction_generation BIGINT NOT NULL DEFAULT 0 CHECK (source_friction_generation >= 0),
    computation_version VARCHAR(80) NOT NULL,
    status VARCHAR(16) NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','running','completed','failed','cancelled')),
    attempts INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    available_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    lease_owner VARCHAR(120), lease_expires_at TIMESTAMPTZ,
    checkpoint JSONB NOT NULL DEFAULT '{}'::jsonb CHECK (jsonb_typeof(checkpoint)='object'),
    last_error_code VARCHAR(64),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(), updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (analytics_session_id,source_timeline_generation,source_friction_generation,computation_version)
);
CREATE INDEX idx_analytics_feature_jobs_ready ON analytics_feature_jobs(status,available_at,id)
 WHERE status IN ('pending','running');
CREATE TABLE analytics_feature_materializations (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_user_id UUID NOT NULL,
    analytics_session_id UUID REFERENCES analytics_sessions(id) ON DELETE CASCADE,
    entity_scope VARCHAR(16) NOT NULL CHECK (entity_scope IN ('session','user','feature','target','page','tab','panel')),
    entity_id VARCHAR(160) NOT NULL,
    observation_window_start TIMESTAMPTZ, observation_window_end TIMESTAMPTZ,
    knowledge_cutoff TIMESTAMPTZ NOT NULL,
    source_generations JSONB NOT NULL CHECK (jsonb_typeof(source_generations)='object'),
    source_schema_versions JSONB NOT NULL DEFAULT '{}'::jsonb CHECK (jsonb_typeof(source_schema_versions)='object'),
    computation_version VARCHAR(80) NOT NULL,
    materialization_version INTEGER NOT NULL CHECK (materialization_version > 0),
    data_quality JSONB NOT NULL CHECK (jsonb_typeof(data_quality)='object'),
    publication_status VARCHAR(16) NOT NULL CHECK (publication_status IN ('published','superseded','invalidated')),
    freshness_status VARCHAR(16) NOT NULL DEFAULT 'fresh' CHECK (freshness_status IN ('fresh','stale','invalidated')),
    computed_at TIMESTAMPTZ NOT NULL, published_at TIMESTAMPTZ,
    valid_from TIMESTAMPTZ NOT NULL, valid_to TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK ((entity_scope='user') = (analytics_session_id IS NULL)),
    CHECK (valid_to IS NULL OR valid_to >= valid_from),
    CHECK (publication_status<>'published' OR published_at IS NOT NULL)
);
CREATE INDEX idx_analytics_feature_materialization_entity
 ON analytics_feature_materializations(owner_user_id,entity_scope,entity_id,valid_from DESC);
CREATE INDEX idx_analytics_feature_materialization_pit
 ON analytics_feature_materializations(entity_scope,entity_id,knowledge_cutoff DESC,published_at DESC)
 WHERE publication_status='published';
CREATE INDEX idx_analytics_feature_materialization_session
 ON analytics_feature_materializations(analytics_session_id,materialization_version DESC)
 WHERE analytics_session_id IS NOT NULL;
CREATE TABLE analytics_feature_values (
    materialization_id UUID NOT NULL REFERENCES analytics_feature_materializations(id) ON DELETE CASCADE,
    feature_key VARCHAR(100) NOT NULL, definition_version INTEGER NOT NULL,
    value JSONB, value_type VARCHAR(16) NOT NULL CHECK (value_type IN ('integer','number','boolean','string','timestamp','object','null')),
    availability_status VARCHAR(32) NOT NULL CHECK (availability_status IN
      ('available','unavailable','insufficient_data','incomplete_observation','ambiguous_source','stale','suppressed','invalid')),
    reason_code VARCHAR(64),
    quality JSONB NOT NULL CHECK (jsonb_typeof(quality)='object'),
    source_generation_refs JSONB NOT NULL CHECK (jsonb_typeof(source_generation_refs)='object'),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (materialization_id,feature_key,definition_version),
    FOREIGN KEY (feature_key,definition_version) REFERENCES analytics_feature_definitions(feature_key,definition_version),
    CHECK ((availability_status='available' AND reason_code IS NULL AND value IS NOT NULL)
        OR (availability_status<>'available' AND reason_code IS NOT NULL AND value IS NULL))
);
CREATE INDEX idx_analytics_feature_values_key ON analytics_feature_values(feature_key,definition_version,materialization_id);
CREATE TABLE analytics_feature_backfills (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(), requested_by UUID,
    date_from TIMESTAMPTZ NOT NULL, date_to TIMESTAMPTZ NOT NULL,
    dry_run BOOLEAN NOT NULL DEFAULT TRUE, computation_version VARCHAR(80) NOT NULL,
    status VARCHAR(16) NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','running','completed','failed','cancelled')),
    total_sessions BIGINT, processed_sessions BIGINT NOT NULL DEFAULT 0 CHECK (processed_sessions>=0),
    last_error_code VARCHAR(64), created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (date_to > date_from), CHECK (total_sessions IS NULL OR total_sessions >= 0),
    CHECK (processed_sessions <= COALESCE(total_sessions,processed_sessions))
);
CREATE TABLE analytics_feature_backfill_checkpoints (
    backfill_id UUID NOT NULL REFERENCES analytics_feature_backfills(id) ON DELETE CASCADE,
    cursor_started_at TIMESTAMPTZ, cursor_session_id UUID,
    processed_count BIGINT NOT NULL DEFAULT 0 CHECK (processed_count>=0),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (backfill_id)
);
CREATE INDEX idx_analytics_feature_backfills_status ON analytics_feature_backfills(status,created_at);
-- Session projections cascade with analytics_sessions. User-scope rows are explicitly
-- purged by the Analytics consent withdrawal and retention lifecycle.
