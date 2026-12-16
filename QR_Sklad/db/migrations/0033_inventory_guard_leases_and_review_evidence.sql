-- QR-Sklad migration 0033: review evidence, criteria immutability and audited guard lease takeover.
BEGIN;

INSERT INTO qr_sklad.permissions(permission_key,description)
VALUES ('inventory.guard.takeover','Take over an expired inventory session guard lease')
ON CONFLICT(permission_key) DO NOTHING;
INSERT INTO qr_sklad.role_permissions(role_id,permission_id)
SELECT r.id,p.id FROM qr_sklad.roles r CROSS JOIN qr_sklad.permissions p
WHERE r.role_key IN ('admin','inventory_reviewer') AND p.permission_key='inventory.guard.takeover'
ON CONFLICT DO NOTHING;

ALTER TABLE qr_sklad.inventory_session_guards
 ALTER COLUMN lease_until SET DEFAULT (now()+interval '30 minutes'),
 ADD COLUMN lease_owner uuid REFERENCES qr_sklad.app_users(id) ON DELETE RESTRICT,
 ADD COLUMN takeover_count integer NOT NULL DEFAULT 0 CHECK(takeover_count>=0),
 ADD COLUMN last_takeover_at timestamptz;
UPDATE qr_sklad.inventory_session_guards SET lease_until=acquired_at+interval '30 minutes'
WHERE released_at IS NULL AND lease_until IS NULL;

CREATE FUNCTION qr_sklad.assign_inventory_guard_initial_lease()
RETURNS trigger LANGUAGE plpgsql AS $lease$
BEGIN
 SELECT started_by INTO NEW.lease_owner FROM qr_sklad.inventory_sessions WHERE id=NEW.session_id;
 IF NEW.lease_until IS NULL THEN NEW.lease_until:=now()+interval '30 minutes'; END IF;
 RETURN NEW;
END; $lease$;
CREATE TRIGGER trg_inventory_guard_initial_lease
 BEFORE INSERT ON qr_sklad.inventory_session_guards
 FOR EACH ROW EXECUTE FUNCTION qr_sklad.assign_inventory_guard_initial_lease();

CREATE FUNCTION qr_sklad.reject_inventory_criteria_mutation()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 RAISE EXCEPTION 'inventory review criteria are immutable; create a new profile version'
  USING ERRCODE='55000';
END; $$;
CREATE TRIGGER trg_inventory_review_criteria_immutable
 BEFORE UPDATE OR DELETE ON qr_sklad.inventory_review_criteria
 FOR EACH ROW EXECUTE FUNCTION qr_sklad.reject_inventory_criteria_mutation();

CREATE FUNCTION qr_sklad.enforce_inventory_review_evidence()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE v_required boolean;
BEGIN
 SELECT coalesce((risk_policy_snapshot->>'require_evidence')::boolean,false)
 INTO v_required FROM qr_sklad.inventory_sessions WHERE id=NEW.session_id;
 IF v_required AND NEW.evidence='{}'::jsonb THEN
  RAISE EXCEPTION 'evidence is required by the inventory risk policy snapshot'
   USING ERRCODE='23514';
 END IF;
 RETURN NEW;
END; $$;
CREATE TRIGGER trg_inventory_review_evidence_required
 BEFORE INSERT ON qr_sklad.inventory_review_decisions
 FOR EACH ROW EXECUTE FUNCTION qr_sklad.enforce_inventory_review_evidence();

CREATE FUNCTION qr_sklad.takeover_inventory_session_guard(
 p_session uuid,p_actor uuid,p_reason text
) RETURNS integer LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,qr_sklad AS $$
DECLARE v_count integer;
BEGIN
 PERFORM 1 FROM qr_sklad.app_users WHERE id=p_actor AND is_active FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'actor inactive' USING ERRCODE='P0001'; END IF;
 IF length(trim(coalesce(p_reason,''))) NOT BETWEEN 1 AND 2000 THEN
  RAISE EXCEPTION 'guard takeover reason is required' USING ERRCODE='22023';
 END IF;
 PERFORM 1 FROM qr_sklad.inventory_sessions WHERE id=p_session
  AND status IN ('in_progress','counted') FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'inventory session is not active' USING ERRCODE='P0001'; END IF;
 UPDATE qr_sklad.inventory_session_guards
 SET lease_owner=p_actor,lease_until=now()+interval '30 minutes',
     takeover_count=takeover_count+1,last_takeover_at=now()
 WHERE session_id=p_session AND released_at IS NULL AND lease_until<=now();
 GET DIAGNOSTICS v_count=ROW_COUNT;
 IF v_count=0 THEN
  RAISE EXCEPTION 'no expired active inventory guard lease is available for takeover'
   USING ERRCODE='55000';
 END IF;
 INSERT INTO qr_sklad.audit_log(actor_user_id,action,entity_type,entity_id,details)
 VALUES(p_actor,'inventory.guard_taken_over','inventory_session',p_session,
  jsonb_build_object('reason',trim(p_reason),'guards_taken_over',v_count));
 RETURN v_count;
END; $$;
REVOKE ALL ON FUNCTION qr_sklad.takeover_inventory_session_guard(uuid,uuid,text) FROM PUBLIC;

COMMIT;
