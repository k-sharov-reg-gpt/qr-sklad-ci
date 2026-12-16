-- QR-Sklad migration v0.10: worker indexes and append-only security audit.
-- Additive only; migrations 0001-0009 remain immutable.
BEGIN;

CREATE INDEX ix_custody_overdue_due
 ON qr_sklad.custody_records(expected_return_at,id)
 WHERE status IN ('active','partially_returned') AND expected_return_at IS NOT NULL;

DROP TRIGGER IF EXISTS trg_security_audit_immutable ON qr_sklad.security_audit;
CREATE TRIGGER trg_security_audit_immutable
 BEFORE UPDATE OR DELETE ON qr_sklad.security_audit
 FOR EACH ROW EXECUTE FUNCTION qr_sklad.reject_ledger_mutation();

CREATE INDEX ix_auth_sessions_expired
 ON qr_sklad.auth_sessions(expires_at)
 WHERE revoked_at IS NULL;

COMMIT;
