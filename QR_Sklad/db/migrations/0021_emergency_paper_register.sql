-- QR-Sklad migration 0021: numbered emergency paper forms and late-entry reconciliation.
-- Additive only; migrations 0001-0020 are immutable.
BEGIN;

INSERT INTO qr_sklad.permissions(permission_key,description) VALUES
 ('emergency.paper.issue','Issue and void numbered emergency paper forms'),
 ('emergency.paper.register','Register paper-documented physical operations after system recovery')
ON CONFLICT(permission_key) DO NOTHING;

INSERT INTO qr_sklad.role_permissions(role_id,permission_id)
SELECT r.id,p.id FROM qr_sklad.roles r CROSS JOIN qr_sklad.permissions p
WHERE r.role_key='admin' AND p.permission_key IN ('emergency.paper.issue','emergency.paper.register')
ON CONFLICT DO NOTHING;

CREATE TABLE qr_sklad.emergency_paper_forms (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 form_number bigint GENERATED ALWAYS AS IDENTITY UNIQUE,
 status text NOT NULL DEFAULT 'issued' CHECK(status IN ('issued','used','void')),
 issued_to uuid NOT NULL REFERENCES qr_sklad.app_users(id) ON DELETE RESTRICT,
 issued_by uuid NOT NULL REFERENCES qr_sklad.app_users(id) ON DELETE RESTRICT,
 issue_reason text NOT NULL CHECK(length(trim(issue_reason)) BETWEEN 1 AND 2000),
 issued_at timestamptz NOT NULL DEFAULT now(),
 used_at timestamptz,
 voided_by uuid REFERENCES qr_sklad.app_users(id) ON DELETE RESTRICT,
 voided_at timestamptz,
 void_reason text,
 CHECK((status='issued' AND used_at IS NULL AND voided_at IS NULL AND voided_by IS NULL)
    OR (status='used' AND used_at IS NOT NULL AND voided_at IS NULL AND voided_by IS NULL)
    OR (status='void' AND used_at IS NULL AND voided_at IS NOT NULL AND voided_by IS NOT NULL
        AND length(trim(coalesce(void_reason,'')))>0))
);
CREATE INDEX ix_emergency_paper_forms_status ON qr_sklad.emergency_paper_forms(status,form_number);

CREATE TABLE qr_sklad.emergency_paper_entries (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 form_id uuid NOT NULL UNIQUE REFERENCES qr_sklad.emergency_paper_forms(id) ON DELETE RESTRICT,
 stock_event_id uuid NOT NULL UNIQUE REFERENCES qr_sklad.stock_events(id) ON DELETE RESTRICT,
 operation_type text NOT NULL CHECK(operation_type IN ('receipt','issue','transfer','return','placement','correction','write_off')),
 occurred_at timestamptz NOT NULL,
 registered_at timestamptz NOT NULL DEFAULT now(),
 recorded_by uuid NOT NULL REFERENCES qr_sklad.app_users(id) ON DELETE RESTRICT,
 recipient_user_id uuid NOT NULL REFERENCES qr_sklad.app_users(id) ON DELETE RESTRICT,
 project_id uuid REFERENCES qr_sklad.projects(id) ON DELETE RESTRICT,
 purpose text NOT NULL CHECK(length(trim(purpose)) BETWEEN 1 AND 1000),
 basis text NOT NULL CHECK(length(trim(basis)) BETWEEN 1 AND 2000),
 recipient_confirmed_at timestamptz NOT NULL,
 source_reference text NOT NULL CHECK(length(trim(source_reference)) BETWEEN 1 AND 500)
);
CREATE INDEX ix_emergency_paper_entries_occurred ON qr_sklad.emergency_paper_entries(occurred_at DESC);
CREATE INDEX ix_emergency_paper_entries_recorded ON qr_sklad.emergency_paper_entries(registered_at DESC);

CREATE TABLE qr_sklad.emergency_paper_entry_lines (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 entry_id uuid NOT NULL REFERENCES qr_sklad.emergency_paper_entries(id) ON DELETE RESTRICT,
 line_no integer NOT NULL CHECK(line_no>0),
 product_id uuid NOT NULL REFERENCES qr_sklad.products(id) ON DELETE RESTRICT,
 quantity numeric(20,6) NOT NULL CHECK(quantity>0),
 from_location_id uuid REFERENCES qr_sklad.locations(id) ON DELETE RESTRICT,
 to_location_id uuid REFERENCES qr_sklad.locations(id) ON DELETE RESTRICT,
 notes text NOT NULL DEFAULT '',
 UNIQUE(entry_id,line_no),
 CHECK(from_location_id IS NOT NULL OR to_location_id IS NOT NULL)
);
CREATE INDEX ix_emergency_paper_entry_lines_entry ON qr_sklad.emergency_paper_entry_lines(entry_id,line_no);

CREATE FUNCTION qr_sklad.issue_emergency_paper_form(p_issued_to uuid,p_reason text,p_actor uuid)
RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,qr_sklad AS $$
DECLARE v_id uuid:=gen_random_uuid(); v_number bigint;
BEGIN
 PERFORM 1 FROM qr_sklad.app_users WHERE id=p_actor AND is_active FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'issuing actor is inactive' USING ERRCODE='P0001'; END IF;
 PERFORM 1 FROM qr_sklad.app_users WHERE id=p_issued_to AND is_active FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'form recipient is inactive' USING ERRCODE='P0001'; END IF;
 IF p_reason IS NULL OR length(trim(p_reason)) NOT BETWEEN 1 AND 2000 THEN
  RAISE EXCEPTION 'emergency form issue reason is required' USING ERRCODE='22023';
 END IF;
 INSERT INTO qr_sklad.emergency_paper_forms(id,issued_to,issued_by,issue_reason)
 VALUES(v_id,p_issued_to,p_actor,trim(p_reason)) RETURNING form_number INTO v_number;
 INSERT INTO qr_sklad.audit_log(actor_user_id,action,entity_type,entity_id,details)
 VALUES(p_actor,'emergency.paper_form_issued','emergency_paper_form',v_id,
  jsonb_build_object('form_number',v_number,'issued_to',p_issued_to,'reason',trim(p_reason)));
 RETURN v_id;
END; $$;

CREATE FUNCTION qr_sklad.void_emergency_paper_form(p_form uuid,p_reason text,p_actor uuid)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,qr_sklad AS $$
DECLARE v_number bigint;
BEGIN
 PERFORM 1 FROM qr_sklad.app_users WHERE id=p_actor AND is_active FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'voiding actor is inactive' USING ERRCODE='P0001'; END IF;
 IF p_reason IS NULL OR length(trim(p_reason)) NOT BETWEEN 1 AND 2000 THEN
  RAISE EXCEPTION 'void reason is required' USING ERRCODE='22023';
 END IF;
 UPDATE qr_sklad.emergency_paper_forms
 SET status='void',voided_by=p_actor,voided_at=now(),void_reason=trim(p_reason)
 WHERE id=p_form AND status='issued' RETURNING form_number INTO v_number;
 IF NOT FOUND THEN RAISE EXCEPTION 'only an unused issued form can be voided' USING ERRCODE='P0001'; END IF;
 INSERT INTO qr_sklad.audit_log(actor_user_id,action,entity_type,entity_id,details)
 VALUES(p_actor,'emergency.paper_form_voided','emergency_paper_form',p_form,
  jsonb_build_object('form_number',v_number,'reason',trim(p_reason)));
END; $$;

CREATE FUNCTION qr_sklad.register_emergency_paper_entry(
 p_form uuid,p_event uuid,p_operation_type text,p_occurred_at timestamptz,
 p_recipient uuid,p_project uuid,p_purpose text,p_basis text,
 p_recipient_confirmed_at timestamptz,p_source_reference text,p_lines jsonb,p_actor uuid
) RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,qr_sklad AS $$
DECLARE
 v_id uuid:=gen_random_uuid(); v_form_number bigint; v_event_type text; v_line jsonb;
 v_product uuid; v_quantity numeric; v_from uuid; v_to uuid; v_notes text;
 v_precision integer; v_line_no integer:=0;
BEGIN
 PERFORM 1 FROM qr_sklad.app_users WHERE id=p_actor AND is_active FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'recording actor is inactive' USING ERRCODE='P0001'; END IF;
 PERFORM 1 FROM qr_sklad.app_users WHERE id=p_recipient AND is_active FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'recipient is inactive' USING ERRCODE='P0001'; END IF;
 SELECT form_number INTO v_form_number FROM qr_sklad.emergency_paper_forms
 WHERE id=p_form AND status='issued' FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'paper form is not issued or has already been used/voided' USING ERRCODE='P0001'; END IF;
 SELECT event_type INTO v_event_type FROM qr_sklad.stock_events WHERE id=p_event FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'linked stock event does not exist' USING ERRCODE='P0001'; END IF;
 IF p_operation_type IS NULL OR NOT (
   (p_operation_type='receipt' AND v_event_type='receipt') OR
   (p_operation_type='issue' AND v_event_type='issue') OR
   (p_operation_type='transfer' AND v_event_type IN ('movement','transfer_dispatch','transfer_receipt')) OR
   (p_operation_type='return' AND v_event_type='custody_return') OR
   (p_operation_type='placement' AND v_event_type='placement') OR
   (p_operation_type='correction' AND v_event_type='correction') OR
   (p_operation_type='write_off' AND v_event_type='write_off')
 ) THEN
  RAISE EXCEPTION 'paper operation type does not match the linked stock event' USING ERRCODE='22023';
 END IF;
 IF p_occurred_at IS NULL OR p_recipient_confirmed_at IS NULL
    OR p_purpose IS NULL OR length(trim(p_purpose)) NOT BETWEEN 1 AND 1000
    OR p_basis IS NULL OR length(trim(p_basis)) NOT BETWEEN 1 AND 2000
    OR p_source_reference IS NULL OR length(trim(p_source_reference)) NOT BETWEEN 1 AND 500
    OR p_lines IS NULL THEN
  RAISE EXCEPTION 'paper entry requires original time, recipient confirmation, purpose, basis, source reference and lines' USING ERRCODE='22023';
 END IF;
 IF jsonb_typeof(p_lines)<>'array' OR jsonb_array_length(p_lines)<1 OR jsonb_array_length(p_lines)>100 THEN
  RAISE EXCEPTION 'paper entry requires 1..100 line objects' USING ERRCODE='22023';
 END IF;
 INSERT INTO qr_sklad.emergency_paper_entries(
  id,form_id,stock_event_id,operation_type,occurred_at,recorded_by,recipient_user_id,
  project_id,purpose,basis,recipient_confirmed_at,source_reference
 ) VALUES(v_id,p_form,p_event,p_operation_type,p_occurred_at,p_actor,p_recipient,
  p_project,trim(p_purpose),trim(p_basis),p_recipient_confirmed_at,trim(p_source_reference));
 FOR v_line IN SELECT value FROM jsonb_array_elements(p_lines)
 LOOP
  v_line_no:=v_line_no+1;
  v_product:=(v_line->>'product_id')::uuid;
  v_quantity:=(v_line->>'quantity')::numeric;
  v_from:=nullif(v_line->>'from_location_id','')::uuid;
  v_to:=nullif(v_line->>'to_location_id','')::uuid;
  v_notes:=coalesce(v_line->>'notes','');
  SELECT quantity_precision INTO v_precision FROM qr_sklad.products
  WHERE id=v_product AND is_active FOR SHARE;
  IF NOT FOUND OR v_quantity IS NULL OR v_quantity<=0 OR v_quantity<>round(v_quantity,v_precision) THEN
   RAISE EXCEPTION 'paper entry line has an invalid or inactive product or quantity precision' USING ERRCODE='22023';
  END IF;
  IF (p_operation_type IN ('receipt','return','placement') AND v_to IS NULL)
     OR (p_operation_type IN ('issue','write_off') AND v_from IS NULL)
     OR (p_operation_type IN ('transfer','correction') AND v_from IS NULL AND v_to IS NULL) THEN
   RAISE EXCEPTION 'paper entry line is missing the physical source/destination location' USING ERRCODE='22023';
  END IF;
  IF v_from IS NOT NULL AND NOT EXISTS (
    SELECT 1 FROM qr_sklad.stock_movements sm
    JOIN qr_sklad.stock_balances fb ON fb.id=sm.from_balance_id
    WHERE sm.event_id=p_event AND sm.product_id=v_product
      AND sm.quantity=v_quantity AND fb.location_id=v_from
  ) THEN
   RAISE EXCEPTION 'paper source location does not match a physical stock movement in the linked event' USING ERRCODE='22023';
  END IF;
  IF v_to IS NOT NULL AND NOT EXISTS (
    SELECT 1 FROM qr_sklad.stock_movements sm
    JOIN qr_sklad.stock_balances tb ON tb.id=sm.to_balance_id
    WHERE sm.event_id=p_event AND sm.product_id=v_product
      AND sm.quantity=v_quantity AND tb.location_id=v_to
  ) THEN
   RAISE EXCEPTION 'paper destination location does not match a physical stock movement in the linked event' USING ERRCODE='22023';
  END IF;
  INSERT INTO qr_sklad.emergency_paper_entry_lines(entry_id,line_no,product_id,quantity,
   from_location_id,to_location_id,notes)
  VALUES(v_id,v_line_no,v_product,v_quantity,v_from,v_to,v_notes);
 END LOOP;
 UPDATE qr_sklad.emergency_paper_forms SET status='used',used_at=now() WHERE id=p_form;
 INSERT INTO qr_sklad.audit_log(actor_user_id,action,entity_type,entity_id,details)
 VALUES(p_actor,'emergency.paper_entry_registered','emergency_paper_entry',v_id,
  jsonb_build_object('form_number',v_form_number,'stock_event_id',p_event,
   'operation_type',p_operation_type,'occurred_at',p_occurred_at,
   'registered_at',now(),'source_reference',trim(p_source_reference),
   'line_count',v_line_no,'recipient_user_id',p_recipient));
 RETURN v_id;
END; $$;

REVOKE ALL ON FUNCTION qr_sklad.issue_emergency_paper_form(uuid,text,uuid) FROM PUBLIC;
REVOKE ALL ON FUNCTION qr_sklad.void_emergency_paper_form(uuid,text,uuid) FROM PUBLIC;
REVOKE ALL ON FUNCTION qr_sklad.register_emergency_paper_entry(uuid,uuid,text,timestamptz,uuid,uuid,text,text,timestamptz,text,jsonb,uuid) FROM PUBLIC;

COMMIT;
