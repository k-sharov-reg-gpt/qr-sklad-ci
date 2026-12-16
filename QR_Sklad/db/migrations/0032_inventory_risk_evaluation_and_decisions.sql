-- QR-Sklad migration 0032: risk evaluation at count time and enforced independent review.
BEGIN;

INSERT INTO qr_sklad.role_permissions(role_id,permission_id)
SELECT r.id,p.id FROM qr_sklad.roles r CROSS JOIN qr_sklad.permissions p
WHERE r.role_key IN ('admin','inventory_reviewer')
 AND p.permission_key='inventory.decision.record'
ON CONFLICT DO NOTHING;

ALTER TABLE qr_sklad.inventory_lines
 ADD COLUMN risk_percentage numeric(12,6),
 ADD COLUMN requires_independent_review boolean NOT NULL DEFAULT false;

CREATE FUNCTION qr_sklad.evaluate_inventory_line_risk()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE v_snapshot jsonb; v_threshold numeric; v_zero_threshold numeric;
BEGIN
 SELECT risk_policy_snapshot INTO v_snapshot FROM qr_sklad.inventory_sessions
 WHERE id=NEW.session_id;
 v_threshold:=coalesce((v_snapshot->>'percentage_threshold')::numeric,0);
 v_zero_threshold:=coalesce((v_snapshot->>'zero_system_absolute_threshold')::numeric,0);
 IF NEW.system_quantity=0 THEN
  NEW.risk_percentage:=NULL;
  NEW.requires_independent_review:=abs(NEW.counted_quantity-NEW.system_quantity)>v_zero_threshold;
 ELSE
  NEW.risk_percentage:=abs(NEW.counted_quantity-NEW.system_quantity)/NEW.system_quantity*100;
  NEW.requires_independent_review:=NEW.risk_percentage>v_threshold;
 END IF;
 RETURN NEW;
END; $$;
CREATE TRIGGER trg_inventory_line_risk_evaluation
 BEFORE UPDATE OF counted_quantity ON qr_sklad.inventory_lines
 FOR EACH ROW WHEN (NEW.counted_quantity IS DISTINCT FROM OLD.counted_quantity)
 EXECUTE FUNCTION qr_sklad.evaluate_inventory_line_risk();

-- Risky lines must each have an approval tied to the exact count revision being reviewed.
CREATE FUNCTION qr_sklad.enforce_inventory_risk_review()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF NEW.status='reviewed' AND OLD.status IS DISTINCT FROM NEW.status THEN
  IF EXISTS (
   SELECT 1 FROM qr_sklad.inventory_lines il
   WHERE il.session_id=NEW.id AND il.requires_independent_review
    AND NOT EXISTS (
     SELECT 1 FROM qr_sklad.inventory_review_decisions d
     WHERE d.session_id=NEW.id AND d.line_id=il.id
       AND d.decision='approve' AND d.count_revision=il.count_revision
       AND d.actor_user_id IS DISTINCT FROM NEW.started_by
    )
  ) THEN
   RAISE EXCEPTION 'each risky inventory line requires approval for its current count revision'
    USING ERRCODE='42501';
  END IF;
 END IF;
 RETURN NEW;
END; $$;
CREATE TRIGGER trg_inventory_risk_review_required
 BEFORE UPDATE OF status ON qr_sklad.inventory_sessions
 FOR EACH ROW EXECUTE FUNCTION qr_sklad.enforce_inventory_risk_review();

-- A recount invalidates approvals for the previous revision by construction.
-- Recount decisions reopen a counted session; its old decisions remain immutable.
CREATE OR REPLACE FUNCTION qr_sklad.record_inventory_review_decision(
 p_session uuid,p_decision text,p_notes text,p_actor uuid,p_line uuid DEFAULT NULL,
 p_evidence jsonb DEFAULT '{}'::jsonb
) RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,qr_sklad AS $$
DECLARE v_id uuid:=gen_random_uuid(); v_started uuid; v_status text; v_revision integer;
BEGIN
 PERFORM 1 FROM qr_sklad.app_users WHERE id=p_actor AND is_active FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'actor inactive' USING ERRCODE='P0001'; END IF;
 IF p_decision NOT IN ('approve','recount','reject') OR length(trim(coalesce(p_notes,''))) NOT BETWEEN 1 AND 2000
   OR jsonb_typeof(coalesce(p_evidence,'{}'::jsonb))<>'object' THEN
  RAISE EXCEPTION 'decision, notes and evidence are invalid' USING ERRCODE='22023';
 END IF;
 SELECT started_by,status INTO v_started,v_status FROM qr_sklad.inventory_sessions
 WHERE id=p_session FOR UPDATE;
 IF NOT FOUND OR v_status NOT IN ('in_progress','counted','reviewed') THEN
  RAISE EXCEPTION 'inventory session is not reviewable' USING ERRCODE='P0001';
 END IF;
 IF p_actor=v_started OR EXISTS(SELECT 1 FROM qr_sklad.inventory_lines
    WHERE session_id=p_session AND counted_by=p_actor) THEN
  RAISE EXCEPTION 'reviewer must be independent from starter and counters' USING ERRCODE='42501';
 END IF;
 IF p_line IS NOT NULL THEN
  SELECT count_revision INTO v_revision FROM qr_sklad.inventory_lines
  WHERE id=p_line AND session_id=p_session FOR UPDATE;
  IF NOT FOUND THEN RAISE EXCEPTION 'inventory line not found' USING ERRCODE='P0001'; END IF;
 END IF;
 INSERT INTO qr_sklad.inventory_review_decisions
  (id,session_id,decision,actor_user_id,notes,line_id,count_revision,evidence)
 VALUES(v_id,p_session,p_decision,p_actor,trim(p_notes),p_line,v_revision,coalesce(p_evidence,'{}'::jsonb));
 INSERT INTO qr_sklad.audit_log(actor_user_id,action,entity_type,entity_id,details)
 VALUES(p_actor,'inventory.review_decision.'||p_decision,'inventory_session',p_session,
  jsonb_build_object('decision_id',v_id,'line_id',p_line,'count_revision',v_revision));
 IF p_decision='recount' THEN
  UPDATE qr_sklad.inventory_sessions SET status='in_progress',completed_at=NULL,reviewed_by=NULL
   WHERE id=p_session AND status IN ('counted','reviewed');
 ELSIF p_decision='approve' AND v_status='counted' THEN
  PERFORM qr_sklad.review_inventory_session(p_session,p_actor);
 END IF;
 RETURN v_id;
END; $$;

-- Preserve exact recount reason in append-only history via transaction-local context.
CREATE OR REPLACE FUNCTION qr_sklad.capture_inventory_count_revision()
RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE v_reason text;
BEGIN
 IF NEW.counted_quantity IS DISTINCT FROM OLD.counted_quantity THEN
  NEW.count_revision := OLD.count_revision + 1;
  v_reason:=nullif(current_setting('qr_sklad.inventory_count_reason',true),'');
  INSERT INTO qr_sklad.inventory_line_count_history
   (session_id,line_id,revision,previous_quantity,counted_quantity,actor_user_id,reason)
  VALUES(NEW.session_id,NEW.id,NEW.count_revision,OLD.counted_quantity,NEW.counted_quantity,
         coalesce(NEW.counted_by,OLD.counted_by),v_reason);
 END IF;
 RETURN NEW;
END; $$;

COMMIT;
