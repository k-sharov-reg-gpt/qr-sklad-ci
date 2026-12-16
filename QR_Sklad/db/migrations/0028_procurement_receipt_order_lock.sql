-- QR-Sklad migration 0028: serialize purchase receipt updates per order.
-- Additive only; migrations 0001-0027 remain immutable.
BEGIN;

CREATE OR REPLACE FUNCTION qr_sklad.record_purchase_receipt_line(p_receipt uuid,p_order_line uuid,
 p_received numeric,p_accepted numeric,p_stock_event uuid,p_reason text,p_actor uuid)
RETURNS uuid LANGUAGE plpgsql AS $$
DECLARE v_id uuid:=gen_random_uuid(); v_order uuid; v_product uuid; v_ordered numeric; v_already numeric;
 v_precision integer; v_payload jsonb;
BEGIN
 PERFORM 1 FROM qr_sklad.app_users WHERE id=p_actor AND is_active FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'actor is inactive' USING ERRCODE='P0001'; END IF;
 SELECT order_id INTO v_order FROM qr_sklad.purchase_receipts WHERE id=p_receipt FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'purchase receipt not found' USING ERRCODE='P0001'; END IF;
 -- Serialize all receipt-line writes for this order, including writes to different lines.
 -- This makes the final order status calculation observe every earlier committed receipt.
 PERFORM 1 FROM qr_sklad.purchase_orders
 WHERE id=v_order AND status IN ('approved','partially_received') FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'purchase order is not open for receipt' USING ERRCODE='P0001'; END IF;
 SELECT product_id,ordered_quantity,received_quantity INTO v_product,v_ordered,v_already
 FROM qr_sklad.purchase_order_lines WHERE id=p_order_line AND order_id=v_order FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'purchase order line not found' USING ERRCODE='P0001'; END IF;
 SELECT quantity_precision INTO v_precision FROM qr_sklad.products WHERE id=v_product;
 IF p_received IS NULL OR p_received<=0 OR p_accepted IS NULL OR p_accepted<0 OR p_accepted>p_received
    OR p_received<>round(p_received,v_precision) OR p_accepted<>round(p_accepted,v_precision)
    OR v_already+p_received>v_ordered THEN
  RAISE EXCEPTION 'invalid receipt quantities or receipt exceeds ordered quantity' USING ERRCODE='22023';
 END IF;
 IF p_accepted=0 AND p_stock_event IS NOT NULL OR p_accepted>0 AND p_stock_event IS NULL THEN
  RAISE EXCEPTION 'accepted quantity must be linked to its stock receipt event' USING ERRCODE='22023';
 END IF;
 IF p_received<>p_accepted AND length(trim(coalesce(p_reason,'')))=0 THEN
  RAISE EXCEPTION 'discrepancy reason is required' USING ERRCODE='22023';
 END IF;
 IF p_stock_event IS NOT NULL THEN
  SELECT payload INTO v_payload FROM qr_sklad.stock_events
  WHERE id=p_stock_event AND event_type='receipt' FOR SHARE;
  IF NOT FOUND OR v_payload->>'product_id' IS DISTINCT FROM v_product::text
     OR (v_payload->>'quantity')::numeric IS DISTINCT FROM p_accepted THEN
   RAISE EXCEPTION 'stock event does not match accepted purchase quantity and product' USING ERRCODE='22023';
  END IF;
 END IF;
 INSERT INTO qr_sklad.purchase_receipt_lines(id,receipt_id,order_line_id,quantity_received,
  quantity_accepted,stock_event_id,discrepancy_reason)
 VALUES(v_id,p_receipt,p_order_line,p_received,p_accepted,p_stock_event,
  CASE WHEN p_received=p_accepted THEN NULL ELSE trim(p_reason) END);
 UPDATE qr_sklad.purchase_order_lines SET received_quantity=received_quantity+p_received
 WHERE id=p_order_line;
 UPDATE qr_sklad.purchase_orders po SET status=CASE
  WHEN NOT EXISTS(SELECT 1 FROM qr_sklad.purchase_order_lines l
                  WHERE l.order_id=po.id AND l.received_quantity<l.ordered_quantity) THEN 'received'
  ELSE 'partially_received' END
 WHERE po.id=v_order;
 IF p_received<>p_accepted THEN
  INSERT INTO qr_sklad.purchase_claims(receipt_line_id,reason)
  VALUES(v_id,trim(p_reason));
 END IF;
 INSERT INTO qr_sklad.audit_log(actor_user_id,action,entity_type,entity_id,details)
 VALUES(p_actor,'procurement.receipt_line_recorded','purchase_receipt_line',v_id,
  jsonb_build_object('receipt_id',p_receipt,'order_line_id',p_order_line,
    'quantity_received',p_received,'quantity_accepted',p_accepted,'stock_event_id',p_stock_event));
 RETURN v_id;
END; $$;

COMMIT;
