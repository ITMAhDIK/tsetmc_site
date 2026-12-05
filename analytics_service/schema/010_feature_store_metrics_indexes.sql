CREATE INDEX idx_analytics_feature_jobs_failed
 ON analytics_feature_jobs(updated_at,id) WHERE status='failed';
CREATE INDEX idx_analytics_user_feature_jobs_failed
 ON analytics_user_feature_jobs(updated_at,user_id) WHERE status='failed';
CREATE INDEX idx_analytics_feature_materializations_stale
 ON analytics_feature_materializations(computed_at,owner_user_id)
 WHERE publication_status='published' AND freshness_status='stale';
