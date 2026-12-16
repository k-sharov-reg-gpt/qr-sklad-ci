-- QR-Sklad migration v0.5: custody lifecycle and inventory posting.
-- Additive only; migrations 0001-0004 remain immutable.
BEGIN;

CREATE OR REPLACE FUNCTION qr_sklad.create_custody(
 p_recipient_type text,p_recipient_ref text,purpose_type text,p_purpose_ref text,
 p_expected_return_at timestamptz,p_lines jsonb,p_actor_user_id uuid
) RETURNS uuid LANGUAGE plpgsql AS $$
DECLARE
 v_id uuid:=gen_random_uuid(); v_event uuid:=gen_random_uuid(); v_item record;
 v_balance qr_sklad.stock_balances%ROWTYPE; v_precision smallint; v_no integer:=0;
BEGIN
 PERFORM 1 FROM qr_sklad.app_users WHERE id=p_actor_user_id AND is_active FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'actor does not exist or is inactive' USING ERRCODE='P0001'; END IF;
 IF p_recipient_type NOT IN ('employee','team','department','contractor','other')
    OR p_purpose_ref IS NOT NULL AND p_purpose_ref<>trim(p_purpose_ref)
    OR p_lines IS NULL OR jsonb_typeof(p_lines)<>'array' OR jsonb_array_length(p_lines)=0 THEN
  RAISE EXCEPTION 'invalid custody header or lines' USING ERRCODE='22023';
 END IF;
 IF EXISTS (SELECT 1 FROM jsonb_to_recordset(p_lines) AS x(source_balance_id uuid,quantity numeric)
            GROUP BY source_balance_id HAVING count(*)>1) THEN
  RAISE EXCEPTION 'duplicate source balance in custody lines' USING ERRCODE='22023';
 END IF;
 INSERT INTO qr_sklad.stock_events(id,event_type,actor_user_id,payload)
  VALUES(v_event,'custody_handover',p_actor_user_id,jsonb_build_object(
   'recipient_type',p_recipient_type,'recipient_ref',p_recipient_ref,'purpose_type',purpose_type,
   'purpose_ref',p_purpose_ref,'line_count',jsonb_array_length(p_lines)));
 INSERT INTO qr_sklad.custody_records(id,recipient_type,recipient_ref,purpose_type,purpose_ref,
   expected_return_at,handed_over_event_id,created_by)
  VALUES(v_id,p_recipient_type,p_recipient_ref,purpose_type,p_purpose_ref,
   p_expected_return_at,v_event,p_actor_user_id);
 FOR v_item IN
  SELECT x.product_id,x.source_balance_id,x.quantity
  FROM jsonb_to_recordset(p_lines) AS x(product_id uuid,source_balance_id uuid,quantity numeric)
  ORDER BY x.source_balance_id
 LOOP
  SELECT * INTO v_balance FROM qr_sklad.stock_balances
   WHERE id=v_item.source_balance_id AND product_id=v_item.product_id FOR UPDATE;
  IF NOT FOUND OR v_balance.quality_status<>'good' OR v_balance.quantity-v_balance.reserved_quantity<v_item.quantity THEN
   RAISE EXCEPTION 'custody source stock unavailable or invalid' USING ERRCODE='P0001';
  END IF;
  SELECT quantity_precision INTO v_precision FROM qr_sklad.products WHERE id=v_item.product_id AND is_active;
  IF NOT FOUND OR v_item.quantity IS NULL OR v_item.quantity<=0 OR
     v_item.quantity<>round(v_item.quantity,v_precision) THEN
   RAISE EXCEPTION 'inactive product or custody quantity precision mismatch' USING ERRCODE='22023';
  END IF;
  UPDATE qr_sklad.stock_balances SET quantity=quantity-v_item.quantity,updated_at=now() WHERE id=v_balance.id;
  v_no:=v_no+1;
  INSERT INTO qr_sklad.custody_lines(custody_id,line_no,product_id,source_balance_id,quantity_handed_over)
   VALUES(v_id,v_no,v_item.product_id,v_balance.id,v_item.quantity);
  INSERT INTO qr_sklad.stock_movements(event_id,line_no,product_id,from_balance_id,to_balance_id,quantity)
   VALUES(v_event,v_no,v_item.product_id,v_balance.id,NULL,v_item.quantity);
 END LOOP;
 INSERT INTO qr_sklad.audit_log(actor_user_id,action,entity_type,entity_id,event_id,details)
  VALUES(p_actor_user_id,'custody.handed_over','custody',v_id,v_event,
   jsonb_build_object('recipient_type',p_recipient_type,'recipient_ref',p_recipient_ref,'line_count',v_no));
 RETURN v_id;
END;
$$;

CREATE OR REPLACE FUNCTION qr_sklad.return_custody_line(
 p_custody_id uuid,p_line_id uuid,p_quantity numeric,p_condition text,p_actor_user_id uuid
) RETURNS uuid LANGUAGE plpgsql AS $$
DECLARE
 v_custody qr_sklad.custody_records%ROWTYPE; v_line qr_sklad.custody_lines%ROWTYPE;
 v_source qr_sklad.stock_balances%ROWTYPE; v_target uuid; v_event uuid:=gen_random_uuid();
 v_accounted numeric(20,6);
BEGIN
 PERFORM 1 FROM qr_sklad.app_users WHERE id=p_actor_user_id AND is_active FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'actor does not exist or is inactive' USING ERRCODE='P0001'; END IF;
 IF p_condition NOT IN ('good','damaged','lost') OR p_quantity IS NULL OR p_quantity<=0 OR p_quantity<>round(p_quantity,6) THEN
  RAISE EXCEPTION 'invalid custody return condition or quantity' USING ERRCODE='22023';
 END IF;
 SELECT * INTO v_custody FROM qr_sklad.custody_records WHERE id=p_custody_id FOR UPDATE;
 IF NOT FOUND OR v_custody.status NOT IN ('active','partially_returned','overdue') THEN
  RAISE EXCEPTION 'custody record is not active' USING ERRCODE='P0001';
 END IF;
 SELECT * INTO v_line FROM qr_sklad.custody_lines
  WHERE id=p_line_id AND custody_id=p_custody_id FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'custody line not found' USING ERRCODE='P0001'; END IF;
 v_accounted:=v_line.quantity_returned+v_line.quantity_damaged+v_line.quantity_lost;
 IF v_accounted+p_quantity>v_line.quantity_handed_over THEN
  RAISE EXCEPTION 'return exceeds outstanding custody quantity' USING ERRCODE='22023';
 END IF;
 SELECT * INTO v_source FROM qr_sklad.stock_balances WHERE id=v_line.source_balance_id;
 IF p_condition IN ('good','damaged') THEN
  INSERT INTO qr_sklad.stock_balances(product_id,location_id,lot_id,quality_status,section_code,quantity)
   VALUES(v_line.product_id,v_source.location_id,v_source.lot_id,
          CASE WHEN p_condition='good' THEN 'good' ELSE 'defective' END,v_source.section_code,p_quantity)
   ON CONFLICT (product_id,location_id,lot_id,quality_status,section_code)
   DO UPDATE SET quantity=qr_sklad.stock_balances.quantity+EXCLUDED.quantity,updated_at=now()
   RETURNING id INTO v_target;
 END IF;
 INSERT INTO qr_sklad.stock_events(id,event_type,actor_user_id,payload)
  VALUES(v_event,'custody_return',p_actor_user_id,jsonb_build_object(
   'custody_id',p_custody_id,'line_id',p_line_id,'quantity',p_quantity,'condition',p_condition));
 UPDATE qr_sklad.custody_lines SET
  quantity_returned=quantity_returned+CASE WHEN p_condition='good' THEN p_quantity ELSE 0 END,
  quantity_damaged=quantity_damaged+CASE WHEN p_condition='damaged' THEN p_quantity ELSE 0 END,
  quantity_lost=quantity_lost+CASE WHEN p_condition='lost' THEN p_quantity ELSE 0 END
  WHERE id=p_line_id;
 IF p_condition IN ('good','damaged') THEN
  INSERT INTO qr_sklad.stock_movements(event_id,line_no,product_id,from_balance_id,to_balance_id,quantity)
   VALUES(v_event,1,v_line.product_id,NULL,v_target,p_quantity);
 END IF;
 IF NOT EXISTS (
  SELECT 1 FROM qr_sklad.custody_lines cl WHERE cl.custody_id=p_custody_id
   AND cl.quantity_returned+cl.quantity_damaged+cl.quantity_lost<cl.quantity_handed_over
 ) THEN
  UPDATE qr_sklad.custody_records SET status='returned',closed_at=now() WHERE id=p_custody_id;
 ELSE
  UPDATE qr_sklad.custody_records SET status='partially_returned' WHERE id=p_custody_id;
 END IF;
 INSERT INTO qr_sklad.audit_log(actor_user_id,action,entity_type,entity_id,event_id,details)
  VALUES(p_actor_user_id,'custody.returned','custody',p_custody_id,v_event,
   jsonb_build_object('line_id',p_line_id,'quantity',p_quantity,'condition',p_condition));
 RETURN v_event;
END;
$$;

CREATE OR REPLACE FUNCTION qr_sklad.start_inventory_session(
 p_location_id uuid,p_actor_user_id uuid,p_notes text DEFAULT NULL
) RETURNS uuid LANGUAGE plpgsql AS $$
DECLARE v_id uuid:=gen_random_uuid();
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
 RETURN v_id;
END;
$$;

CREATE OR REPLACE FUNCTION qr_sklad.count_inventory_line(
 p_session_id uuid,p_line_id uuid,p_counted_quantity numeric,p_actor_user_id uuid
) RETURNS void LANGUAGE plpgsql AS $$
BEGIN
 PERFORM 1 FROM qr_sklad.app_users WHERE id=p_actor_user_id AND is_active FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'actor does not exist or is inactive' USING ERRCODE='P0001'; END IF;
 IF p_counted_quantity IS NULL OR p_counted_quantity<0 OR p_counted_quantity<>round(p_counted_quantity,6) THEN
  RAISE EXCEPTION 'counted quantity must be non-negative with at most six decimals' USING ERRCODE='22023';
 END IF;
 UPDATE qr_sklad.inventory_lines il SET counted_quantity=p_counted_quantity,counted_by=p_actor_user_id,counted_at=now()
  FROM qr_sklad.inventory_sessions s
  WHERE il.id=p_line_id AND il.session_id=p_session_id AND s.id=il.session_id AND s.status='in_progress';
 IF NOT FOUND THEN RAISE EXCEPTION 'inventory line/session is not countable' USING ERRCODE='P0001'; END IF;
 IF NOT EXISTS (SELECT 1 FROM qr_sklad.inventory_lines WHERE session_id=p_session_id AND counted_quantity IS NULL) THEN
  UPDATE qr_sklad.inventory_sessions SET status='counted',completed_at=now() WHERE id=p_session_id;
 END IF;
END;
$$;

CREATE OR REPLACE FUNCTION qr_sklad.review_inventory_session(
 p_session_id uuid,p_actor_user_id uuid
) RETURNS void LANGUAGE plpgsql AS $$
DECLARE v_started_by uuid;
BEGIN
 PERFORM 1 FROM qr_sklad.app_users WHERE id=p_actor_user_id AND is_active FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'actor does not exist or is inactive' USING ERRCODE='P0001'; END IF;
 SELECT started_by INTO v_started_by FROM qr_sklad.inventory_sessions WHERE id=p_session_id AND status='counted' FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'inventory session is not ready for review' USING ERRCODE='P0001'; END IF;
 IF v_started_by=p_actor_user_id THEN RAISE EXCEPTION 'inventory review requires a different user' USING ERRCODE='42501'; END IF;
 UPDATE qr_sklad.inventory_sessions SET status='reviewed',reviewed_by=p_actor_user_id WHERE id=p_session_id;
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
 SELECT * INTO v_session FROM qr_sklad.inventory_sessions WHERE id=p_session_id AND status='reviewed' FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'inventory session is not reviewed' USING ERRCODE='P0001'; END IF;
 IF EXISTS (SELECT 1 FROM qr_sklad.inventory_lines WHERE session_id=p_session_id AND counted_quantity IS NULL) THEN
  RAISE EXCEPTION 'inventory session has uncounted lines' USING ERRCODE='P0001';
 END IF;
 PERFORM b.id FROM qr_sklad.stock_balances b JOIN qr_sklad.inventory_lines il ON il.stock_balance_id=b.id
  WHERE il.session_id=p_session_id ORDER BY b.id FOR UPDATE OF b;
 IF EXISTS (
  SELECT 1 FROM qr_sklad.inventory_lines il JOIN qr_sklad.stock_balances b ON b.id=il.stock_balance_id
  WHERE il.session_id=p_session_id AND (b.quantity<>il.system_quantity OR b.reserved_quantity>il.counted_quantity)
 ) THEN RAISE EXCEPTION 'inventory snapshot is stale or count would violate reservations' USING ERRCODE='40001'; END IF;
 INSERT INTO qr_sklad.stock_events(id,event_type,actor_user_id,payload)
  VALUES(v_event,'correction',p_actor_user_id,jsonb_build_object('inventory_session_id',p_session_id));
 FOR v_line IN SELECT il.*,b.product_id FROM qr_sklad.inventory_lines il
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
   jsonb_build_object('adjustment_lines',v_no));
 RETURN v_event;
END;
$$;

COMMIT;
