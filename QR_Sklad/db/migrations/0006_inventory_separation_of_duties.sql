-- QR-Sklad migration v0.6: enforce inventory separation of duties and empty-session lifecycle.
-- Additive only; migrations 0001-0005 remain immutable.
BEGIN;

CREATE OR REPLACE FUNCTION qr_sklad.start_inventory_session(
 p_location_id uuid,p_actor_user_id uuid,p_notes text DEFAULT NULL
) RETURNS uuid LANGUAGE plpgsql AS $$
DECLARE v_id uuid:=gen_random_uuid(); v_line_count integer;
BEGIN
 PERFORM 1 FROM qr_sklad.app_users WHERE id=p_actor_user_id AND is_active FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'actor does not exist or is inactive' USING ERRCODE='P0001'; END IF;
 PERFORM 1 FROM qr_sklad.locations WHERE id=p_location_id AND is_active FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'inventory location is missing or inactive' USING ERRCODE='P0001'; END IF;
 INSERT INTO qr_sklad.inventory_sessions(id,status,started_by,started_at,notes)
  VALUES(v_id,'in_progress',p_actor_user_id,now(),p_notes);
 INSERT INTO qr_sklad.inventory_lines(session_id,line_no,stock_balance_id,system_quantity)
  SELECT v_id,row_number() OVER(ORDER BY b.id),b.id,b.quantity
  FROM qr_sklad.stock_balances b WHERE b.location_id=p_location_id;
 GET DIAGNOSTICS v_line_count = ROW_COUNT;
 IF v_line_count=0 THEN
  UPDATE qr_sklad.inventory_sessions SET status='counted',completed_at=now() WHERE id=v_id;
 END IF;
 RETURN v_id;
END;
$$;

CREATE OR REPLACE FUNCTION qr_sklad.review_inventory_session(
 p_session_id uuid,p_actor_user_id uuid
) RETURNS void LANGUAGE plpgsql AS $$
DECLARE v_started_by uuid;
BEGIN
 PERFORM 1 FROM qr_sklad.app_users WHERE id=p_actor_user_id AND is_active FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'actor does not exist or is inactive' USING ERRCODE='P0001'; END IF;
 SELECT started_by INTO v_started_by
 FROM qr_sklad.inventory_sessions WHERE id=p_session_id AND status='counted' FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'inventory session is not ready for review' USING ERRCODE='P0001'; END IF;
 IF v_started_by=p_actor_user_id OR EXISTS (
  SELECT 1 FROM qr_sklad.inventory_lines
  WHERE session_id=p_session_id AND counted_by=p_actor_user_id
 ) THEN
  RAISE EXCEPTION 'inventory review requires a user distinct from starter and all counters' USING ERRCODE='42501';
 END IF;
 UPDATE qr_sklad.inventory_sessions SET status='reviewed',reviewed_by=p_actor_user_id
 WHERE id=p_session_id;
END;
$$;

CREATE OR REPLACE FUNCTION qr_sklad.post_inventory_session(
 p_session_id uuid,p_actor_user_id uuid
) RETURNS uuid LANGUAGE plpgsql AS $$
DECLARE
 v_session qr_sklad.inventory_sessions%ROWTYPE; v_event uuid:=gen_random_uuid();
 v_line record; v_delta numeric(20,6); v_no integer:=0;
BEGIN
 PERFORM 1 FROM qr_sklad.app_users WHERE id=p_actor_user_id AND is_active FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'actor does not exist or is inactive' USING ERRCODE='P0001'; END IF;
 SELECT * INTO v_session FROM qr_sklad.inventory_sessions
 WHERE id=p_session_id AND status='reviewed' FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'inventory session is not reviewed' USING ERRCODE='P0001'; END IF;
 IF v_session.reviewed_by IS DISTINCT FROM p_actor_user_id THEN
  RAISE EXCEPTION 'only the independent reviewer may post this inventory session' USING ERRCODE='42501';
 END IF;
 IF EXISTS (SELECT 1 FROM qr_sklad.inventory_lines WHERE session_id=p_session_id AND counted_quantity IS NULL) THEN
  RAISE EXCEPTION 'inventory session has uncounted lines' USING ERRCODE='P0001';
 END IF;
 PERFORM b.id FROM qr_sklad.stock_balances b
 JOIN qr_sklad.inventory_lines il ON il.stock_balance_id=b.id
 WHERE il.session_id=p_session_id ORDER BY b.id FOR UPDATE OF b;
 IF EXISTS (
  SELECT 1 FROM qr_sklad.inventory_lines il
  JOIN qr_sklad.stock_balances b ON b.id=il.stock_balance_id
  WHERE il.session_id=p_session_id
    AND (b.quantity<>il.system_quantity OR b.reserved_quantity>il.counted_quantity)
 ) THEN
  RAISE EXCEPTION 'inventory snapshot is stale or count would violate reservations' USING ERRCODE='40001';
 END IF;
 INSERT INTO qr_sklad.stock_events(id,event_type,actor_user_id,payload)
  VALUES(v_event,'correction',p_actor_user_id,
   jsonb_build_object('inventory_session_id',p_session_id,'reviewed_by',v_session.reviewed_by));
 FOR v_line IN
  SELECT il.*,b.product_id FROM qr_sklad.inventory_lines il
  JOIN qr_sklad.stock_balances b ON b.id=il.stock_balance_id
  WHERE il.session_id=p_session_id ORDER BY il.stock_balance_id
 LOOP
  v_delta:=v_line.counted_quantity-v_line.system_quantity;
  IF v_delta<>0 THEN
   UPDATE qr_sklad.stock_balances SET quantity=v_line.counted_quantity,updated_at=now()
   WHERE id=v_line.stock_balance_id;
   v_no:=v_no+1;
   INSERT INTO qr_sklad.stock_movements(event_id,line_no,product_id,from_balance_id,to_balance_id,quantity)
    VALUES(v_event,v_no,v_line.product_id,
     CASE WHEN v_delta<0 THEN v_line.stock_balance_id ELSE NULL END,
     CASE WHEN v_delta>0 THEN v_line.stock_balance_id ELSE NULL END,abs(v_delta));
  END IF;
 END LOOP;
 UPDATE qr_sklad.inventory_sessions SET status='posted' WHERE id=p_session_id;
 INSERT INTO qr_sklad.audit_log(actor_user_id,action,entity_type,entity_id,event_id,details)
  VALUES(p_actor_user_id,'inventory.posted','inventory_session',p_session_id,v_event,
   jsonb_build_object('adjustment_lines',v_no,'reviewed_by',v_session.reviewed_by));
 RETURN v_event;
END;
$$;

COMMIT;
