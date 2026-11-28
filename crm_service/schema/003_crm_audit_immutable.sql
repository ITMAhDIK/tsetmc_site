-- CRM security audit trail is append-only. Corrections are new events.
CREATE OR REPLACE FUNCTION crm_reject_audit_mutation()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  RAISE EXCEPTION 'CRM audit records are append-only';
END;
$$;
DROP TRIGGER IF EXISTS trg_crm_audit_immutable ON crm_audit_log;
CREATE TRIGGER trg_crm_audit_immutable
  BEFORE UPDATE OR DELETE ON crm_audit_log
  FOR EACH ROW EXECUTE FUNCTION crm_reject_audit_mutation();
