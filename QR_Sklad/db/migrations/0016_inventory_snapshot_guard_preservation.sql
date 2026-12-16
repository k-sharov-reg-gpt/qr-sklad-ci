-- QR-Sklad migration 0016: preserve 0008 location snapshot serialization with 0014 self-confirmation.
-- Fixes a regression found by disposable PostgreSQL 16 CI; migrations 0001-0015 remain immutable.
BEGIN;
CREATE OR REPLACE FUNCTION qr_sklad.post_inventory_session(p_session_id uuid,p_actor_user_id uuid)
RETURNS uuid LANGUAGE plpgsql AS $$
DECLARE v_session qr_sklad.inventory_sessions%ROWTYPE; v_event uuid:=gen_random_uuid();
 v_line record; v_delta numeric(20,6); v_no integer:=0; v_has_discrepancy boolean;
BEGIN
 PERFORM 1 FROM qr_sklad.app_users WHERE id=p_actor_user_id AND is_active FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'actor is inactive' USING ERRCODE='P0001'; END IF;
 SELECT * INTO v_session FROM qr_sklad.inventory_sessions
 WHERE id=p_session_id AND status IN ('counted','reviewed') FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'inventory session is not ready to post' USING ERRCODE='P0001'; END IF;
 IF v_session.location_id IS NULL THEN
  RAISE EXCEPTION 'inventory session has no location snapshot metadata; create a new session' USING ERRCODE='55000';
 END IF;
 SELECT EXISTS(SELECT 1 FROM qr_sklad.inventory_lines WHERE session_id=p_session_id
  AND counted_quantity<>system_quantity) INTO v_has_discrepancy;
 IF v_session.status='counted' THEN
  IF v_has_discrepancy OR v_session.started_by IS DISTINCT FROM p_actor_user_id OR EXISTS(
   SELECT 1 FROM qr_sklad.inventory_lines WHERE session_id=p_session_id AND counted_by IS DISTINCT FROM p_actor_user_id)
  THEN RAISE EXCEPTION 'inventory with discrepancy or another counter requires independent review' USING ERRCODE='42501'; END IF;
 ELSIF v_session.reviewed_by IS DISTINCT FROM p_actor_user_id THEN
  RAISE EXCEPTION 'only the independent reviewer may post this inventory session' USING ERRCODE='42501'; END IF;
 IF EXISTS(SELECT 1 FROM qr_sklad.inventory_lines WHERE session_id=p_session_id AND counted_quantity IS NULL) THEN
  RAISE EXCEPTION 'inventory session has uncounted lines' USING ERRCODE='P0001'; END IF;
 -- Preserve migration 0008's location lock: it serializes FK inserts of new balances.
 PERFORM 1 FROM qr_sklad.locations WHERE id=v_session.location_id FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'inventory location no longer exists' USING ERRCODE='P0001'; END IF;
 -- Lock every balance in this location in stable order, not only the snapshotted rows.
 PERFORM id FROM qr_sklad.stock_balances WHERE location_id=v_session.location_id ORDER BY id FOR UPDATE;
 IF EXISTS(SELECT 1 FROM qr_sklad.stock_balances b WHERE b.location_id=v_session.location_id
  AND NOT EXISTS(SELECT 1 FROM qr_sklad.inventory_lines il
   WHERE il.session_id=p_session_id AND il.stock_balance_id=b.id)) THEN
  RAISE EXCEPTION 'inventory snapshot is stale: new stock balance appeared after count started' USING ERRCODE='40001';
 END IF;
 IF EXISTS(SELECT 1 FROM qr_sklad.inventory_lines il JOIN qr_sklad.stock_balances b ON b.id=il.stock_balance_id
  WHERE il.session_id=p_session_id AND (b.quantity<>il.system_quantity OR b.reserved_quantity>il.counted_quantity))
 THEN RAISE EXCEPTION 'inventory snapshot is stale or count would violate reservations' USING ERRCODE='40001'; END IF;
 INSERT INTO qr_sklad.stock_events(id,event_type,actor_user_id,payload)
 VALUES(v_event,'correction',p_actor_user_id,jsonb_build_object('inventory_session_id',p_session_id,
  'reviewed_by',v_session.reviewed_by,'location_id',v_session.location_id,
  'independent_review_required',v_has_discrepancy));
 FOR v_line IN SELECT il.*,b.product_id FROM qr_sklad.inventory_lines il
  JOIN qr_sklad.stock_balances b ON b.id=il.stock_balance_id WHERE il.session_id=p_session_id ORDER BY il.stock_balance_id LOOP
  v_delta:=v_line.counted_quantity-v_line.system_quantity;
  IF v_delta<>0 THEN
   UPDATE qr_sklad.stock_balances SET quantity=v_line.counted_quantity,updated_at=now() WHERE id=v_line.stock_balance_id;
   v_no:=v_no+1;
   INSERT INTO qr_sklad.stock_movements(event_id,line_no,product_id,from_balance_id,to_balance_id,quantity)
   VALUES(v_event,v_no,v_line.product_id,CASE WHEN v_delta<0 THEN v_line.stock_balance_id ELSE NULL END,
    CASE WHEN v_delta>0 THEN v_line.stock_balance_id ELSE NULL END,abs(v_delta));
  END IF;
 END LOOP;
 UPDATE qr_sklad.inventory_sessions SET status='posted' WHERE id=p_session_id;
 INSERT INTO qr_sklad.audit_log(actor_user_id,action,entity_type,entity_id,event_id,details)
 VALUES(p_actor_user_id,'inventory.posted','inventory_session',p_session_id,v_event,
  jsonb_build_object('adjustment_lines',v_no,'reviewed_by',v_session.reviewed_by,
   'location_id',v_session.location_id,'independent_review_required',v_has_discrepancy));
 RETURN v_event;
END; $$;
COMMIT;
