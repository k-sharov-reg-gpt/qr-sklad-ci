-- QR-Sklad migration 0034: legacy review compatibility without weakening revision-bound risk approvals.
BEGIN;

CREATE OR REPLACE FUNCTION qr_sklad.review_inventory_session(
 p_session_id uuid,p_actor_user_id uuid
) RETURNS void LANGUAGE plpgsql AS $$
DECLARE v_started_by uuid; v_status text; v_has_decisions boolean;
BEGIN
 PERFORM 1 FROM qr_sklad.app_users WHERE id=p_actor_user_id AND is_active FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'actor does not exist or is inactive' USING ERRCODE='P0001'; END IF;
 SELECT started_by,status INTO v_started_by,v_status
 FROM qr_sklad.inventory_sessions WHERE id=p_session_id AND status='counted' FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'inventory session is not ready for review' USING ERRCODE='P0001'; END IF;
 IF v_started_by=p_actor_user_id OR EXISTS (
  SELECT 1 FROM qr_sklad.inventory_lines
  WHERE session_id=p_session_id AND counted_by=p_actor_user_id
 ) THEN
  RAISE EXCEPTION 'inventory review requires a user distinct from starter and all counters' USING ERRCODE='42501';
 END IF;

 -- Backward-compatible bodyless review: when no explicit decisions exist, record
 -- an audited line approval for every risky current revision before transitioning.
 SELECT EXISTS(SELECT 1 FROM qr_sklad.inventory_review_decisions WHERE session_id=p_session_id)
 INTO v_has_decisions;
 IF NOT v_has_decisions THEN
  INSERT INTO qr_sklad.inventory_review_decisions
   (session_id,decision,actor_user_id,notes,line_id,count_revision,evidence)
  SELECT p_session_id,'approve',p_actor_user_id,
         'Legacy session-level review endpoint; approval bound to current count revision.',
         il.id,il.count_revision,'{}'::jsonb
  FROM qr_sklad.inventory_lines il
  WHERE il.session_id=p_session_id AND il.requires_independent_review;
 END IF;

 UPDATE qr_sklad.inventory_sessions SET status='reviewed',reviewed_by=p_actor_user_id
 WHERE id=p_session_id;
END; $$;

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
 ELSIF p_decision='approve' AND v_status='counted' AND NOT EXISTS (
  SELECT 1 FROM qr_sklad.inventory_lines il
  WHERE il.session_id=p_session AND il.requires_independent_review
   AND NOT EXISTS (
    SELECT 1 FROM qr_sklad.inventory_review_decisions d
    WHERE d.session_id=p_session AND d.line_id=il.id AND d.decision='approve'
      AND d.count_revision=il.count_revision
   )
 ) THEN
  PERFORM qr_sklad.review_inventory_session(p_session,p_actor);
 END IF;
 RETURN v_id;
END; $$;

CREATE FUNCTION qr_sklad.prevent_post_after_current_rejection()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF NEW.status='posted' AND OLD.status IS DISTINCT FROM NEW.status AND EXISTS (
  SELECT 1 FROM qr_sklad.inventory_review_decisions d
  JOIN qr_sklad.inventory_lines il ON il.id=d.line_id
  WHERE d.session_id=NEW.id AND d.decision='reject'
    AND d.count_revision=il.count_revision
 ) THEN
  RAISE EXCEPTION 'a current count revision has an unresolved reject decision; recount is required'
   USING ERRCODE='42501';
 END IF;
 RETURN NEW;
END; $$;
CREATE TRIGGER trg_inventory_reject_blocks_post
 BEFORE UPDATE OF status ON qr_sklad.inventory_sessions
 FOR EACH ROW EXECUTE FUNCTION qr_sklad.prevent_post_after_current_rejection();

COMMIT;
