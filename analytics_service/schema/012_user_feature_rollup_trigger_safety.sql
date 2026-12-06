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
     WHERE user_id=p_user_id AND dimension=p_dimension AND dimension_value=p_value
       AND reference_count+p_delta>0;
    IF NOT FOUND THEN
      DELETE FROM analytics_user_feature_dimension_members
       WHERE user_id=p_user_id AND dimension=p_dimension AND dimension_value=p_value
         AND reference_count=(-p_delta);
      IF NOT FOUND THEN RAISE EXCEPTION 'user_feature_dimension_reference_missing'; END IF;
    END IF;
  END IF;
END;
$$;

CREATE OR REPLACE FUNCTION set_analytics_user_feature_session_start_day()
RETURNS TRIGGER LANGUAGE plpgsql AS $$
BEGIN
  NEW.session_start_day=(NEW.session_started_at AT TIME ZONE 'UTC')::date;
  RETURN NEW;
END;
$$;
CREATE TRIGGER trg_analytics_user_feature_session_start_day
BEFORE INSERT OR UPDATE OF session_started_at ON analytics_user_feature_contributions
FOR EACH ROW EXECUTE FUNCTION set_analytics_user_feature_session_start_day();
