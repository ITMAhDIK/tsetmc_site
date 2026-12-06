-- Phase 7 dashboard read path: enforce the current-materialization invariant
-- and support bounded UTC reporting-window lookups.
DO $$
BEGIN
    IF EXISTS (
        SELECT 1
          FROM analytics_feature_materializations
         WHERE analytics_session_id IS NOT NULL
           AND publication_status='published'
           AND valid_to IS NULL
         GROUP BY analytics_session_id,entity_scope,entity_id,computation_version
        HAVING COUNT(*) > 1
    ) THEN
        RAISE EXCEPTION
          'Phase 7 dashboard index preflight failed: duplicate current session materializations exist';
    END IF;
END $$;

-- The Phase 6 worker supersedes the prior published row before inserting its
-- replacement. Enforce that invariant in PostgreSQL so dashboard reads need
-- not sort and deduplicate every current session/surface materialization.
CREATE UNIQUE INDEX IF NOT EXISTS uq_analytics_feature_materialization_current_session_scope
    ON analytics_feature_materializations
       (analytics_session_id,entity_scope,entity_id,computation_version)
 WHERE analytics_session_id IS NOT NULL
   AND publication_status='published'
   AND valid_to IS NULL;

CREATE INDEX IF NOT EXISTS idx_analytics_feature_materialization_dashboard_end
    ON analytics_feature_materializations
       (entity_scope,computation_version,observation_window_end)
    INCLUDE (owner_user_id,analytics_session_id,entity_id,published_at)
 WHERE analytics_session_id IS NOT NULL
   AND publication_status='published'
   AND freshness_status='fresh'
   AND valid_to IS NULL;

CREATE INDEX IF NOT EXISTS idx_analytics_feature_materialization_dashboard_start
    ON analytics_feature_materializations
       (entity_scope,computation_version,observation_window_start)
    INCLUDE (owner_user_id,analytics_session_id)
 WHERE analytics_session_id IS NOT NULL
   AND publication_status='published'
   AND freshness_status='fresh'
   AND valid_to IS NULL;
