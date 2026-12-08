-- Defence in depth: application queries are owner-scoped and PostgreSQL also
-- filters/checks every private row using a transaction-local authenticated UUID.
-- The runtime role is not a superuser and does not own these tables.

DO $$
DECLARE
  table_name text;
  policy_name text;
BEGIN
  FOREACH table_name IN ARRAY ARRAY[
    'workspace_watchlists',
    'workspace_watchlist_symbols',
    'workspace_entities',
    'workspace_alert_rules',
    'workspace_alert_events',
    'workspace_entity_snapshots',
    'workspace_preferences',
    'workspace_audit_log'
  ]
  LOOP
    EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY', table_name);
    EXECUTE format('ALTER TABLE public.%I FORCE ROW LEVEL SECURITY', table_name);

    policy_name := 'tenant_isolation_' || table_name;
    EXECUTE format(
      'CREATE POLICY %I ON public.%I
         USING (user_id = NULLIF(current_setting(''app.user_id'', true), '''')::uuid)
         WITH CHECK (user_id = NULLIF(current_setting(''app.user_id'', true), '''')::uuid)',
      policy_name,
      table_name
    );
  END LOOP;
END;
$$;
