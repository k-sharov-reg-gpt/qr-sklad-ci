-- QR-Sklad migration 0029: enforce product quantity precision in custody returns.
-- Additive only; migrations 0001-0028 remain immutable.
BEGIN;

CREATE OR REPLACE FUNCTION qr_sklad.return_custody_line(
 p_custody_id uuid,p_line_id uuid,p_quantity numeric,p_condition text,p_actor_user_id uuid
) RETURNS uuid LANGUAGE plpgsql AS $$
DECLARE
 v_custody qr_sklad.custody_records%ROWTYPE;
 v_line qr_sklad.custody_lines%ROWTYPE;
 v_source qr_sklad.stock_balances%ROWTYPE;
 v_target uuid;
 v_event uuid:=gen_random_uuid();
 v_accounted numeric(20,6);
 v_precision smallint;
BEGIN
 PERFORM 1 FROM qr_sklad.app_users WHERE id=p_actor_user_id AND is_active FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'actor does not exist or is inactive' USING ERRCODE='P0001'; END IF;
 IF p_condition NOT IN ('good','damaged','lost') OR p_quantity IS NULL OR p_quantity<=0
    OR p_quantity<>round(p_quantity,6) THEN
  RAISE EXCEPTION 'invalid custody return condition or quantity' USING ERRCODE='22023';
 END IF;
 SELECT * INTO v_custody FROM qr_sklad.custody_records WHERE id=p_custody_id FOR UPDATE;
 IF NOT FOUND OR v_custody.status NOT IN ('active','partially_returned','overdue') THEN
  RAISE EXCEPTION 'custody record is not active' USING ERRCODE='P0001';
 END IF;
 SELECT * INTO v_line FROM qr_sklad.custody_lines
  WHERE id=p_line_id AND custody_id=p_custody_id FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'custody line not found' USING ERRCODE='P0001'; END IF;

 -- Enforce the product's unit precision at the database boundary as well as in Python.
 -- Direct SQL callers must not be able to bypass the quantity rule.
 SELECT quantity_precision INTO v_precision
 FROM qr_sklad.products WHERE id=v_line.product_id AND is_active FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'custody product is inactive' USING ERRCODE='P0001'; END IF;
 IF p_quantity<>round(p_quantity,v_precision) THEN
  RAISE EXCEPTION 'custody return quantity precision mismatch' USING ERRCODE='22023';
 END IF;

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

COMMIT;
