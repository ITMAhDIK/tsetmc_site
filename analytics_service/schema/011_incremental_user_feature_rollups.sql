ALTER TABLE analytics_user_feature_contributions ADD COLUMN session_start_day DATE;
UPDATE analytics_user_feature_contributions
   SET session_start_day=(session_started_at AT TIME ZONE 'UTC')::date
 WHERE session_start_day IS NULL;
ALTER TABLE analytics_user_feature_contributions ALTER COLUMN session_start_day SET NOT NULL;

CREATE TABLE analytics_user_feature_rollup_state (
    user_id UUID PRIMARY KEY,
    session_count BIGINT NOT NULL DEFAULT 0 CHECK (session_count >= 0),
    event_count BIGINT NOT NULL DEFAULT 0 CHECK (event_count >= 0),
    feature_view_count BIGINT NOT NULL DEFAULT 0 CHECK (feature_view_count >= 0),
    interaction_count BIGINT NOT NULL DEFAULT 0 CHECK (interaction_count >= 0),
    repeated_click_candidate_count BIGINT NOT NULL DEFAULT 0 CHECK (repeated_click_candidate_count >= 0),
    friction_covered_session_count BIGINT NOT NULL DEFAULT 0 CHECK (friction_covered_session_count >= 0),
    partial_session_count BIGINT NOT NULL DEFAULT 0 CHECK (partial_session_count >= 0),
    max_timeline_generation BIGINT NOT NULL DEFAULT 0 CHECK (max_timeline_generation >= 0),
    max_friction_generation BIGINT NOT NULL DEFAULT 0 CHECK (max_friction_generation >= 0),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE analytics_user_feature_dimension_members (
    user_id UUID NOT NULL,
    dimension VARCHAR(32) NOT NULL CHECK (dimension IN ('page','tab','panel','session_start_day')),
    dimension_value TEXT NOT NULL,
    reference_count BIGINT NOT NULL CHECK (reference_count > 0),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id,dimension,dimension_value)
);
CREATE INDEX idx_analytics_user_feature_dimension_lookup
 ON analytics_user_feature_dimension_members(user_id,dimension);
CREATE INDEX idx_analytics_user_feature_contributions_user_last_activity
 ON analytics_user_feature_contributions(user_id,session_last_activity_at DESC);

INSERT INTO analytics_user_feature_rollup_state
 (user_id,session_count,event_count,feature_view_count,interaction_count,
  repeated_click_candidate_count,friction_covered_session_count,partial_session_count,
  max_timeline_generation,max_friction_generation,updated_at)
SELECT user_id,count(*)::bigint,COALESCE(sum(event_count),0)::bigint,
       COALESCE(sum(feature_view_count),0)::bigint,COALESCE(sum(interaction_count),0)::bigint,
       COALESCE(sum(repeated_click_candidate_count),0)::bigint,
       count(*) FILTER (WHERE friction_available)::bigint,
       count(*) FILTER (WHERE quality_status<>'valid')::bigint,
       COALESCE(max(source_timeline_generation),0)::bigint,
       COALESCE(max(source_friction_generation),0)::bigint,now()
FROM analytics_user_feature_contributions GROUP BY user_id
ON CONFLICT (user_id) DO NOTHING;

INSERT INTO analytics_user_feature_dimension_members(user_id,dimension,dimension_value,reference_count)
SELECT user_id,dimension,dimension_value,count(*)::bigint
FROM (
  SELECT user_id,'page'::varchar AS dimension,value AS dimension_value
    FROM analytics_user_feature_contributions c CROSS JOIN LATERAL unnest(c.page_keys) AS x(value)
  UNION ALL
  SELECT user_id,'tab'::varchar,value FROM analytics_user_feature_contributions c
    CROSS JOIN LATERAL unnest(c.tab_keys) AS x(value)
  UNION ALL
  SELECT user_id,'panel'::varchar,value FROM analytics_user_feature_contributions c
    CROSS JOIN LATERAL unnest(c.panel_keys) AS x(value)
  UNION ALL
  SELECT user_id,'session_start_day'::varchar,session_start_day::text
    FROM analytics_user_feature_contributions
) dimensions
GROUP BY user_id,dimension,dimension_value
ON CONFLICT (user_id,dimension,dimension_value) DO NOTHING;

CREATE OR REPLACE FUNCTION adjust_analytics_user_feature_dimension(
    p_user_id UUID,p_dimension VARCHAR,p_value TEXT,p_delta INTEGER
) RETURNS VOID LANGUAGE plpgsql AS $$
BEGIN
  IF p_delta > 0 THEN
    INSERT INTO analytics_user_feature_dimension_members
      (user_id,dimension,dimension_value,reference_count,updated_at)
    VALUES (p_user_id,p_dimension,p_value,p_delta,now())
    ON CONFLICT (user_id,dimension,dimension_value)
    DO UPDATE SET reference_count=analytics_user_feature_dimension_members.reference_count+EXCLUDED.reference_count,
                  updated_at=now();
  ELSE
    UPDATE analytics_user_feature_dimension_members
       SET reference_count=reference_count+p_delta,updated_at=now()
     WHERE user_id=p_user_id AND dimension=p_dimension AND dimension_value=p_value;
    IF NOT FOUND THEN RAISE EXCEPTION 'user_feature_dimension_reference_missing'; END IF;
    DELETE FROM analytics_user_feature_dimension_members
     WHERE user_id=p_user_id AND dimension=p_dimension AND dimension_value=p_value
       AND reference_count<=0;
  END IF;
END;
$$;

CREATE OR REPLACE FUNCTION maintain_analytics_user_feature_rollup_state()
RETURNS TRIGGER LANGUAGE plpgsql AS $$
DECLARE v TEXT;
BEGIN
  IF TG_OP IN ('UPDATE','DELETE') THEN
    UPDATE analytics_user_feature_rollup_state
       SET session_count=session_count-1,event_count=event_count-OLD.event_count,
           feature_view_count=feature_view_count-OLD.feature_view_count,
           interaction_count=interaction_count-OLD.interaction_count,
           repeated_click_candidate_count=repeated_click_candidate_count-OLD.repeated_click_candidate_count,
           friction_covered_session_count=friction_covered_session_count-CASE WHEN OLD.friction_available THEN 1 ELSE 0 END,
           partial_session_count=partial_session_count-CASE WHEN OLD.quality_status<>'valid' THEN 1 ELSE 0 END,
           updated_at=now()
     WHERE user_id=OLD.user_id;
    FOREACH v IN ARRAY OLD.page_keys LOOP
      PERFORM adjust_analytics_user_feature_dimension(OLD.user_id,'page',v,-1);
    END LOOP;
    FOREACH v IN ARRAY OLD.tab_keys LOOP
      PERFORM adjust_analytics_user_feature_dimension(OLD.user_id,'tab',v,-1);
    END LOOP;
    FOREACH v IN ARRAY OLD.panel_keys LOOP
      PERFORM adjust_analytics_user_feature_dimension(OLD.user_id,'panel',v,-1);
    END LOOP;
    PERFORM adjust_analytics_user_feature_dimension(OLD.user_id,'session_start_day',OLD.session_start_day::text,-1);
    DELETE FROM analytics_user_feature_rollup_state WHERE user_id=OLD.user_id AND session_count<=0;
  END IF;

  IF TG_OP IN ('INSERT','UPDATE') THEN
    INSERT INTO analytics_user_feature_rollup_state
      (user_id,session_count,event_count,feature_view_count,interaction_count,
       repeated_click_candidate_count,friction_covered_session_count,partial_session_count,
       max_timeline_generation,max_friction_generation,updated_at)
    VALUES (NEW.user_id,1,NEW.event_count,NEW.feature_view_count,NEW.interaction_count,
            NEW.repeated_click_candidate_count,
            CASE WHEN NEW.friction_available THEN 1 ELSE 0 END,
            CASE WHEN NEW.quality_status<>'valid' THEN 1 ELSE 0 END,
            NEW.source_timeline_generation,NEW.source_friction_generation,now())
    ON CONFLICT (user_id) DO UPDATE SET
       session_count=analytics_user_feature_rollup_state.session_count+1,
       event_count=analytics_user_feature_rollup_state.event_count+EXCLUDED.event_count,
       feature_view_count=analytics_user_feature_rollup_state.feature_view_count+EXCLUDED.feature_view_count,
       interaction_count=analytics_user_feature_rollup_state.interaction_count+EXCLUDED.interaction_count,
       repeated_click_candidate_count=analytics_user_feature_rollup_state.repeated_click_candidate_count+EXCLUDED.repeated_click_candidate_count,
       friction_covered_session_count=analytics_user_feature_rollup_state.friction_covered_session_count+EXCLUDED.friction_covered_session_count,
       partial_session_count=analytics_user_feature_rollup_state.partial_session_count+EXCLUDED.partial_session_count,
       max_timeline_generation=GREATEST(analytics_user_feature_rollup_state.max_timeline_generation,EXCLUDED.max_timeline_generation),
       max_friction_generation=GREATEST(analytics_user_feature_rollup_state.max_friction_generation,EXCLUDED.max_friction_generation),
       updated_at=now();
    FOREACH v IN ARRAY NEW.page_keys LOOP
      PERFORM adjust_analytics_user_feature_dimension(NEW.user_id,'page',v,1);
    END LOOP;
    FOREACH v IN ARRAY NEW.tab_keys LOOP
      PERFORM adjust_analytics_user_feature_dimension(NEW.user_id,'tab',v,1);
    END LOOP;
    FOREACH v IN ARRAY NEW.panel_keys LOOP
      PERFORM adjust_analytics_user_feature_dimension(NEW.user_id,'panel',v,1);
    END LOOP;
    PERFORM adjust_analytics_user_feature_dimension(NEW.user_id,'session_start_day',NEW.session_start_day::text,1);
  END IF;
  IF TG_OP='DELETE' THEN RETURN OLD; END IF;
  RETURN NEW;
END;
$$;

CREATE TRIGGER trg_analytics_user_feature_rollup_state
AFTER INSERT OR UPDATE OR DELETE ON analytics_user_feature_contributions
FOR EACH ROW EXECUTE FUNCTION maintain_analytics_user_feature_rollup_state();
