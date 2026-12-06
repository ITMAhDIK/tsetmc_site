-- Preserve exact maximum source generations when a session contribution is replaced or deleted.
-- The common insert path remains incremental; only removal/replacement of the current maximum
-- performs an indexed MAX() lookup to refresh provenance accurately.
CREATE OR REPLACE FUNCTION maintain_analytics_user_feature_rollup_state()
RETURNS TRIGGER LANGUAGE plpgsql AS $$
DECLARE
  v TEXT;
  v_old_max_timeline BIGINT;
  v_old_max_friction BIGINT;
BEGIN
  IF TG_OP IN ('UPDATE','DELETE') THEN
    SELECT max_timeline_generation,max_friction_generation
      INTO v_old_max_timeline,v_old_max_friction
      FROM analytics_user_feature_rollup_state
     WHERE user_id=OLD.user_id;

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
    DELETE FROM analytics_user_feature_rollup_state
     WHERE user_id=OLD.user_id AND session_count<=0;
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

  -- AFTER triggers see the replacement row already stored. Recompute only when
  -- the removed row could have supplied the current maximum generation.
  IF TG_OP IN ('UPDATE','DELETE') THEN
    IF v_old_max_timeline IS NOT NULL AND OLD.source_timeline_generation>=v_old_max_timeline THEN
      UPDATE analytics_user_feature_rollup_state
         SET max_timeline_generation=COALESCE(
           (SELECT max(source_timeline_generation)
              FROM analytics_user_feature_contributions WHERE user_id=OLD.user_id),0)
       WHERE user_id=OLD.user_id;
    END IF;
    IF v_old_max_friction IS NOT NULL AND OLD.source_friction_generation>=v_old_max_friction THEN
      UPDATE analytics_user_feature_rollup_state
         SET max_friction_generation=COALESCE(
           (SELECT max(source_friction_generation)
              FROM analytics_user_feature_contributions WHERE user_id=OLD.user_id),0)
       WHERE user_id=OLD.user_id;
    END IF;
  END IF;

  IF TG_OP='DELETE' THEN RETURN OLD; END IF;
  RETURN NEW;
END;
$$;
