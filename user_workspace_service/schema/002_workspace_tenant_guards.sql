-- Enforce tenant ownership even if a future API/worker query omits an owner predicate.
-- Migration 001 already scopes watchlist symbols and entity snapshots with composite FKs.

ALTER TABLE workspace_alert_rules
  ADD CONSTRAINT uq_workspace_alert_rules_user_id_id UNIQUE (user_id, id);

ALTER TABLE workspace_alert_events
  DROP CONSTRAINT workspace_alert_events_rule_id_fkey;

ALTER TABLE workspace_alert_events
  ADD CONSTRAINT fk_workspace_alert_events_user_rule
  FOREIGN KEY (user_id, rule_id)
  REFERENCES workspace_alert_rules (user_id, id)
  ON DELETE RESTRICT;

CREATE OR REPLACE FUNCTION workspace_enforce_alert_scope_owner()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
  IF NEW.scope = 'global' THEN
    IF NEW.scope_id IS NOT NULL THEN
      RAISE EXCEPTION 'global alert must not have a scope id'
        USING ERRCODE = '23503';
    END IF;
    RETURN NEW;
  END IF;

  IF NEW.scope_id IS NULL THEN
    RAISE EXCEPTION 'scoped alert requires a scope id'
      USING ERRCODE = '23503';
  END IF;

  IF NEW.scope = 'watchlist' THEN
    IF NOT EXISTS (
      SELECT 1 FROM workspace_watchlists
      WHERE id = NEW.scope_id AND user_id = NEW.user_id
    ) THEN
      RAISE EXCEPTION 'alert watchlist scope belongs to another user or does not exist'
        USING ERRCODE = '23503';
    END IF;
  ELSIF NEW.scope = 'entity' THEN
    IF NOT EXISTS (
      SELECT 1 FROM workspace_entities
      WHERE id = NEW.scope_id AND user_id = NEW.user_id
    ) THEN
      RAISE EXCEPTION 'alert entity scope belongs to another user or does not exist'
        USING ERRCODE = '23503';
    END IF;
  END IF;

  RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_workspace_alert_scope_owner ON workspace_alert_rules;
CREATE TRIGGER trg_workspace_alert_scope_owner
  BEFORE INSERT OR UPDATE OF user_id, scope, scope_id
  ON workspace_alert_rules
  FOR EACH ROW
  EXECUTE FUNCTION workspace_enforce_alert_scope_owner();
