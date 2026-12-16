-- QR-Sklad migration v0.4: reservation lifecycle and draft transfer creation.
-- Additive only: migrations 0001-0003 remain immutable.
BEGIN;

ALTER TABLE qr_sklad.stock_events DROP CONSTRAINT stock_events_event_type_check;
ALTER TABLE qr_sklad.stock_events ADD CONSTRAINT stock_events_event_type_check CHECK (event_type IN (
 'receipt','placement','movement','transfer_created','transfer_dispatch','transfer_receipt',
 'reservation_created','reservation_released','reservation_fulfilled',
 'issue','custody_handover','custody_return','consumption_confirmed',
 'inventory_counted','correction','write_off','quality_changed','qr_replaced','external_sync'
));

CREATE OR REPLACE FUNCTION qr_sklad.apply_reservation_line(
 p_reservation_id uuid,p_line_id uuid,p_quantity numeric,p_actor_user_id uuid,p_action text
) RETURNS uuid LANGUAGE plpgsql AS $$
DECLARE
 v_res qr_sklad.reservations%ROWTYPE;
 v_line qr_sklad.reservation_lines%ROWTYPE;
 v_balance qr_sklad.stock_balances%ROWTYPE;
 v_event uuid := gen_random_uuid();
 v_remaining numeric(20,6);
 v_status text;
BEGIN
 IF p_action NOT IN ('release','fulfil') OR p_quantity IS NULL OR p_quantity<=0 OR p_quantity<>round(p_quantity,6) THEN
  RAISE EXCEPTION 'invalid reservation action or quantity' USING ERRCODE='22023';
 END IF;
 PERFORM 1 FROM qr_sklad.app_users WHERE id=p_actor_user_id AND is_active FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'actor does not exist or is inactive' USING ERRCODE='P0001'; END IF;
 SELECT * INTO v_res FROM qr_sklad.reservations WHERE id=p_reservation_id FOR UPDATE;
 IF NOT FOUND OR v_res.status NOT IN ('active','partially_fulfilled') THEN
  RAISE EXCEPTION 'reservation is not active' USING ERRCODE='P0001';
 END IF;
 SELECT * INTO v_line FROM qr_sklad.reservation_lines
  WHERE id=p_line_id AND reservation_id=p_reservation_id FOR UPDATE;
 IF NOT FOUND OR p_quantity>v_line.remaining_quantity THEN
  RAISE EXCEPTION 'quantity exceeds remaining reservation line' USING ERRCODE='P0001';
 END IF;
 SELECT * INTO v_balance FROM qr_sklad.stock_balances WHERE id=v_line.stock_balance_id FOR UPDATE;
 IF NOT FOUND OR v_balance.reserved_quantity<p_quantity OR
    (p_action='fulfil' AND v_balance.quantity<p_quantity) THEN
  RAISE EXCEPTION 'reservation balance invariant violated' USING ERRCODE='23514';
 END IF;
 IF p_action='release' THEN
  UPDATE qr_sklad.stock_balances SET reserved_quantity=reserved_quantity-p_quantity,updated_at=now()
   WHERE id=v_balance.id;
  INSERT INTO qr_sklad.stock_events(id,event_type,actor_user_id,payload)
   VALUES(v_event,'reservation_released',p_actor_user_id,
    jsonb_build_object('reservation_id',p_reservation_id,'line_id',p_line_id,'quantity',p_quantity));
 ELSE
  UPDATE qr_sklad.stock_balances
   SET quantity=quantity-p_quantity,reserved_quantity=reserved_quantity-p_quantity,updated_at=now()
   WHERE id=v_balance.id;
  INSERT INTO qr_sklad.stock_events(id,event_type,actor_user_id,payload)
   VALUES(v_event,'reservation_fulfilled',p_actor_user_id,
    jsonb_build_object('reservation_id',p_reservation_id,'line_id',p_line_id,'quantity',p_quantity));
  INSERT INTO qr_sklad.stock_movements(event_id,line_no,product_id,from_balance_id,to_balance_id,quantity)
   VALUES(v_event,1,v_line.product_id,v_balance.id,NULL,p_quantity);
 END IF;
 UPDATE qr_sklad.reservation_lines SET remaining_quantity=remaining_quantity-p_quantity WHERE id=p_line_id
  RETURNING remaining_quantity INTO v_remaining;
 IF NOT EXISTS (SELECT 1 FROM qr_sklad.reservation_lines WHERE reservation_id=p_reservation_id AND remaining_quantity>0) THEN
  v_status:=CASE WHEN p_action='fulfil' THEN 'fulfilled' ELSE 'released' END;
  UPDATE qr_sklad.reservations SET status=v_status,closed_at=now() WHERE id=p_reservation_id;
 ELSE
  UPDATE qr_sklad.reservations SET status=CASE WHEN EXISTS (
    SELECT 1 FROM qr_sklad.reservation_lines WHERE reservation_id=p_reservation_id AND remaining_quantity<quantity
   ) THEN 'partially_fulfilled' ELSE 'active' END WHERE id=p_reservation_id;
 END IF;
 RETURN v_event;
END;
$$;

CREATE OR REPLACE FUNCTION qr_sklad.create_draft_transfer(
 p_source_location_id uuid,p_destination_location_id uuid,p_transit_location_id uuid,
 p_lines jsonb,p_actor_user_id uuid
) RETURNS uuid LANGUAGE plpgsql AS $$
DECLARE
 v_transfer uuid:=gen_random_uuid();
 v_event uuid:=gen_random_uuid();
 v_source qr_sklad.locations%ROWTYPE;
 v_dest qr_sklad.locations%ROWTYPE;
 v_transit qr_sklad.locations%ROWTYPE;
 v_item record;
 v_src qr_sklad.stock_balances%ROWTYPE;
 v_transit_balance uuid;
 v_dest_balance uuid;
 v_line_no integer:=0;
 v_precision smallint;
BEGIN
 PERFORM 1 FROM qr_sklad.app_users WHERE id=p_actor_user_id AND is_active FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'actor does not exist or is inactive' USING ERRCODE='P0001'; END IF;
 SELECT * INTO v_source FROM qr_sklad.locations WHERE id=p_source_location_id AND is_active FOR SHARE;
 SELECT * INTO v_dest FROM qr_sklad.locations WHERE id=p_destination_location_id AND is_active FOR SHARE;
 SELECT * INTO v_transit FROM qr_sklad.locations WHERE id=p_transit_location_id AND is_active FOR SHARE;
 IF v_source.id IS NULL OR v_dest.id IS NULL OR v_transit.id IS NULL OR
    v_transit.location_type<>'transit' OR p_source_location_id=p_destination_location_id OR
    p_source_location_id=p_transit_location_id OR p_destination_location_id=p_transit_location_id THEN
  RAISE EXCEPTION 'invalid or inactive transfer locations' USING ERRCODE='22023';
 END IF;
 IF p_lines IS NULL OR jsonb_typeof(p_lines)<>'array' OR jsonb_array_length(p_lines)=0 THEN
  RAISE EXCEPTION 'transfer lines must be a non-empty JSON array' USING ERRCODE='22023';
 END IF;
 IF EXISTS (SELECT 1 FROM jsonb_to_recordset(p_lines) AS x(source_balance_id uuid,quantity numeric)
            GROUP BY source_balance_id HAVING count(*)>1) THEN
  RAISE EXCEPTION 'duplicate source balance in transfer lines' USING ERRCODE='22023';
 END IF;
 INSERT INTO qr_sklad.stock_events(id,event_type,actor_user_id,payload)
  VALUES(v_event,'transfer_created',p_actor_user_id,
   jsonb_build_object('source_location_id',p_source_location_id,'destination_location_id',p_destination_location_id,
                      'transit_location_id',p_transit_location_id,'line_count',jsonb_array_length(p_lines)));
 INSERT INTO qr_sklad.transfers(id,source_location_id,destination_location_id,transit_location_id,created_by,created_event_id)
  VALUES(v_transfer,p_source_location_id,p_destination_location_id,p_transit_location_id,p_actor_user_id,v_event);
 FOR v_item IN
  SELECT x.product_id,x.source_balance_id,x.quantity
  FROM jsonb_to_recordset(p_lines) AS x(product_id uuid,source_balance_id uuid,quantity numeric)
  ORDER BY x.source_balance_id
 LOOP
  IF v_item.product_id IS NULL OR v_item.source_balance_id IS NULL OR v_item.quantity IS NULL OR v_item.quantity<=0 THEN
   RAISE EXCEPTION 'invalid transfer line fields' USING ERRCODE='22023';
  END IF;
  SELECT * INTO v_src FROM qr_sklad.stock_balances
   WHERE id=v_item.source_balance_id AND product_id=v_item.product_id AND location_id=p_source_location_id
   FOR UPDATE;
  IF NOT FOUND THEN RAISE EXCEPTION 'source balance does not belong to source location/product' USING ERRCODE='23503'; END IF;
  SELECT quantity_precision INTO v_precision FROM qr_sklad.products WHERE id=v_item.product_id AND is_active;
  IF NOT FOUND OR v_item.quantity<>round(v_item.quantity,v_precision) THEN
   RAISE EXCEPTION 'inactive product or quantity precision mismatch' USING ERRCODE='22023';
  END IF;
  IF v_src.quality_status<>'good' OR v_src.quantity-v_src.reserved_quantity<v_item.quantity THEN
   RAISE EXCEPTION 'source balance is not available good stock' USING ERRCODE='P0001';
  END IF;
  INSERT INTO qr_sklad.stock_balances(product_id,location_id,lot_id,quality_status,section_code,quantity)
   VALUES(v_src.product_id,p_transit_location_id,v_src.lot_id,v_src.quality_status,v_src.section_code,0)
   ON CONFLICT (product_id,location_id,lot_id,quality_status,section_code)
   DO UPDATE SET updated_at=now() RETURNING id INTO v_transit_balance;
  INSERT INTO qr_sklad.stock_balances(product_id,location_id,lot_id,quality_status,section_code,quantity)
   VALUES(v_src.product_id,p_destination_location_id,v_src.lot_id,v_src.quality_status,v_src.section_code,0)
   ON CONFLICT (product_id,location_id,lot_id,quality_status,section_code)
   DO UPDATE SET updated_at=now() RETURNING id INTO v_dest_balance;
  v_line_no:=v_line_no+1;
  INSERT INTO qr_sklad.transfer_lines(transfer_id,line_no,product_id,source_balance_id,transit_balance_id,
                                      destination_balance_id,planned_quantity)
   VALUES(v_transfer,v_line_no,v_src.product_id,v_src.id,v_transit_balance,v_dest_balance,v_item.quantity);
 END LOOP;
 RETURN v_transfer;
END;
$$;

COMMIT;
