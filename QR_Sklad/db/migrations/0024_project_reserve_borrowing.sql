-- QR-Sklad migration 0024: controlled project-reserve borrowing and 3-working-day replenishment.
-- Additive only; migrations 0001-0023 are immutable.
BEGIN;

INSERT INTO qr_sklad.permissions(permission_key,description) VALUES
 ('project.reserve.borrow','Use another project reserve with an explicit replenishment obligation'),
 ('project.reserve.replenish','Restore the lender project reserve against a recorded obligation'),
 ('calendar.manage','Configure non-working days used by replenishment deadlines')
ON CONFLICT(permission_key) DO NOTHING;
INSERT INTO qr_sklad.role_permissions(role_id,permission_id)
SELECT r.id,p.id FROM qr_sklad.roles r CROSS JOIN qr_sklad.permissions p
WHERE r.role_key='admin' AND p.permission_key IN
 ('project.reserve.borrow','project.reserve.replenish','calendar.manage')
ON CONFLICT DO NOTHING;

CREATE TABLE qr_sklad.business_calendar (
 calendar_date date PRIMARY KEY,
 is_working_day boolean NOT NULL,
 reason text NOT NULL CHECK(length(trim(reason)) BETWEEN 1 AND 1000),
 updated_by uuid NOT NULL REFERENCES qr_sklad.app_users(id) ON DELETE RESTRICT,
 updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE FUNCTION qr_sklad.add_business_days(p_start date,p_days integer)
RETURNS date LANGUAGE plpgsql STABLE
SET search_path=pg_catalog,qr_sklad AS $$
DECLARE v_date date:=p_start; v_count integer:=0; v_working boolean;
BEGIN
 IF p_start IS NULL OR p_days<0 OR p_days>366 THEN
  RAISE EXCEPTION 'invalid business-day calculation range' USING ERRCODE='22023';
 END IF;
 WHILE v_count<p_days LOOP
  v_date:=v_date+1;
  SELECT is_working_day INTO v_working FROM qr_sklad.business_calendar WHERE calendar_date=v_date;
  IF NOT FOUND THEN v_working:=extract(isodow FROM v_date)<=5; END IF;
  IF v_working THEN v_count:=v_count+1; END IF;
 END LOOP;
 RETURN v_date;
END; $$;

CREATE FUNCTION qr_sklad.set_business_calendar_day(p_date date,p_is_working boolean,p_reason text,p_actor uuid)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,qr_sklad AS $$
BEGIN
 PERFORM 1 FROM qr_sklad.app_users WHERE id=p_actor AND is_active FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'calendar editor is inactive' USING ERRCODE='P0001'; END IF;
 IF p_date IS NULL OR p_is_working IS NULL OR p_reason IS NULL
    OR length(trim(p_reason)) NOT BETWEEN 1 AND 1000 THEN
  RAISE EXCEPTION 'calendar date, working-day flag and reason are required' USING ERRCODE='22023';
 END IF;
 INSERT INTO qr_sklad.business_calendar(calendar_date,is_working_day,reason,updated_by)
 VALUES(p_date,p_is_working,trim(p_reason),p_actor)
 ON CONFLICT(calendar_date) DO UPDATE SET
  is_working_day=EXCLUDED.is_working_day,reason=EXCLUDED.reason,
  updated_by=EXCLUDED.updated_by,updated_at=now();
 INSERT INTO qr_sklad.audit_log(actor_user_id,action,entity_type,entity_id,details)
 VALUES(p_actor,'calendar.day_configured','business_calendar',NULL,
  jsonb_build_object('date',p_date,'is_working_day',p_is_working,'reason',trim(p_reason)));
END; $$;

CREATE TABLE qr_sklad.project_replenishment_obligations (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 lender_project_id uuid NOT NULL REFERENCES qr_sklad.projects(id) ON DELETE RESTRICT,
 borrower_project_id uuid NOT NULL REFERENCES qr_sklad.projects(id) ON DELETE RESTRICT,
 product_id uuid NOT NULL REFERENCES qr_sklad.products(id) ON DELETE RESTRICT,
 quantity numeric(20,6) NOT NULL CHECK(quantity>0),
 fulfilled_quantity numeric(20,6) NOT NULL DEFAULT 0 CHECK(fulfilled_quantity>=0 AND fulfilled_quantity<=quantity),
 due_date date NOT NULL,
 status text NOT NULL DEFAULT 'open' CHECK(status IN ('open','partially_fulfilled','fulfilled')),
 source_reservation_id uuid NOT NULL REFERENCES qr_sklad.reservations(id) ON DELETE RESTRICT,
 source_reservation_line_id uuid NOT NULL REFERENCES qr_sklad.reservation_lines(id) ON DELETE RESTRICT,
 borrow_event_id uuid NOT NULL REFERENCES qr_sklad.stock_events(id) ON DELETE RESTRICT,
 created_by uuid NOT NULL REFERENCES qr_sklad.app_users(id) ON DELETE RESTRICT,
 created_at timestamptz NOT NULL DEFAULT now(),
 notes text NOT NULL DEFAULT '',
 fulfilled_at timestamptz,
 CHECK(lender_project_id<>borrower_project_id),
 CHECK((status='fulfilled' AND fulfilled_quantity=quantity AND fulfilled_at IS NOT NULL)
    OR (status IN ('open','partially_fulfilled') AND fulfilled_quantity<quantity AND fulfilled_at IS NULL))
);
CREATE INDEX ix_project_replenishment_due ON qr_sklad.project_replenishment_obligations(status,due_date);
CREATE INDEX ix_project_replenishment_lender ON qr_sklad.project_replenishment_obligations(lender_project_id,status);

CREATE TABLE qr_sklad.project_replenishment_fulfilments (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 obligation_id uuid NOT NULL REFERENCES qr_sklad.project_replenishment_obligations(id) ON DELETE RESTRICT,
 stock_balance_id uuid NOT NULL REFERENCES qr_sklad.stock_balances(id) ON DELETE RESTRICT,
 reservation_id uuid NOT NULL REFERENCES qr_sklad.reservations(id) ON DELETE RESTRICT,
 reservation_line_id uuid NOT NULL UNIQUE REFERENCES qr_sklad.reservation_lines(id) ON DELETE RESTRICT,
 reservation_event_id uuid NOT NULL REFERENCES qr_sklad.stock_events(id) ON DELETE RESTRICT,
 quantity numeric(20,6) NOT NULL CHECK(quantity>0),
 created_by uuid NOT NULL REFERENCES qr_sklad.app_users(id) ON DELETE RESTRICT,
 created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ix_project_replenishment_fulfilments_obligation
 ON qr_sklad.project_replenishment_fulfilments(obligation_id,created_at);

CREATE FUNCTION qr_sklad.create_project_reserve_borrowing(
 p_reservation uuid,p_line uuid,p_borrower_project uuid,p_quantity numeric,p_notes text,p_actor uuid
) RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,qr_sklad AS $$
DECLARE
 v_lender uuid; v_product uuid; v_remaining numeric; v_precision integer;
 v_event uuid; v_obligation uuid:=gen_random_uuid(); v_due date;
BEGIN
 PERFORM 1 FROM qr_sklad.app_users WHERE id=p_actor AND is_active FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'borrowing actor is inactive' USING ERRCODE='P0001'; END IF;
 PERFORM 1 FROM qr_sklad.projects WHERE id=p_borrower_project FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'borrower project does not exist' USING ERRCODE='P0001'; END IF;
 SELECT p.id,rl.product_id,rl.remaining_quantity,pr.quantity_precision
 INTO v_lender,v_product,v_remaining,v_precision
 FROM qr_sklad.reservations r
 JOIN qr_sklad.projects p ON p.id::text=r.purpose_ref
 JOIN qr_sklad.reservation_lines rl ON rl.reservation_id=r.id
 JOIN qr_sklad.products pr ON pr.id=rl.product_id
 WHERE r.id=p_reservation AND rl.id=p_line AND r.purpose_type='project'
   AND r.status IN ('active','partially_fulfilled') AND rl.remaining_quantity>0
 FOR UPDATE OF r,rl;
 IF NOT FOUND THEN RAISE EXCEPTION 'source project reservation line is not active' USING ERRCODE='P0001'; END IF;
 IF v_lender=p_borrower_project THEN
  RAISE EXCEPTION 'project cannot borrow from its own reserve' USING ERRCODE='22023';
 END IF;
 IF p_quantity IS NULL OR p_quantity<=0 OR p_quantity<>round(p_quantity,v_precision)
    OR p_quantity>v_remaining THEN
  RAISE EXCEPTION 'borrow quantity exceeds the remaining project reserve or product precision' USING ERRCODE='22023';
 END IF;
 v_event:=qr_sklad.apply_reservation_line(p_reservation,p_line,p_quantity,p_actor,'fulfil');
 v_due:=qr_sklad.add_business_days(current_date,3);
 INSERT INTO qr_sklad.project_replenishment_obligations(
  id,lender_project_id,borrower_project_id,product_id,quantity,due_date,
  source_reservation_id,source_reservation_line_id,borrow_event_id,created_by,notes
 ) VALUES(v_obligation,v_lender,p_borrower_project,v_product,p_quantity,v_due,
  p_reservation,p_line,v_event,p_actor,coalesce(trim(p_notes),'')); 
 INSERT INTO qr_sklad.audit_log(actor_user_id,action,entity_type,entity_id,event_id,details)
 VALUES(p_actor,'project.reserve_borrowed','project_replenishment_obligation',v_obligation,v_event,
  jsonb_build_object('lender_project_id',v_lender,'borrower_project_id',p_borrower_project,
   'product_id',v_product,'quantity',p_quantity,'due_date',v_due,
   'source_reservation_id',p_reservation,'source_reservation_line_id',p_line));
 RETURN v_obligation;
END; $$;

CREATE FUNCTION qr_sklad.record_project_replenishment_fulfilment(
 p_obligation uuid,p_balance uuid,p_quantity numeric,p_reservation uuid,
 p_reservation_line uuid,p_reservation_event uuid,p_actor uuid
) RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,qr_sklad AS $$
DECLARE
 v_lender uuid; v_product uuid; v_total numeric; v_fulfilled numeric;
 v_res_project text; v_line_product uuid; v_line_balance uuid; v_line_quantity numeric;
 v_line_remaining numeric; v_new_fulfilled numeric; v_id uuid:=gen_random_uuid();
BEGIN
 PERFORM 1 FROM qr_sklad.app_users WHERE id=p_actor AND is_active FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'replenishment actor is inactive' USING ERRCODE='P0001'; END IF;
 SELECT lender_project_id,product_id,quantity,fulfilled_quantity
 INTO v_lender,v_product,v_total,v_fulfilled
 FROM qr_sklad.project_replenishment_obligations WHERE id=p_obligation
   AND status IN ('open','partially_fulfilled') FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'replenishment obligation is not open' USING ERRCODE='P0001'; END IF;
 IF p_quantity IS NULL OR p_quantity<=0 OR v_fulfilled+p_quantity>v_total THEN
  RAISE EXCEPTION 'replenishment quantity exceeds outstanding obligation' USING ERRCODE='22023';
 END IF;
 SELECT r.purpose_ref,rl.product_id,rl.stock_balance_id,rl.quantity,rl.remaining_quantity
 INTO v_res_project,v_line_product,v_line_balance,v_line_quantity,v_line_remaining
 FROM qr_sklad.reservations r
 JOIN qr_sklad.reservation_lines rl ON rl.reservation_id=r.id
 JOIN qr_sklad.stock_balances b ON b.id=rl.stock_balance_id AND b.product_id=rl.product_id
 WHERE r.id=p_reservation AND rl.id=p_reservation_line
   AND r.purpose_type='project' AND r.status IN ('active','partially_fulfilled')
   AND r.created_event_id=p_reservation_event
 FOR UPDATE OF r,rl;
 IF NOT FOUND OR v_res_project<>v_lender::text OR v_line_product<>v_product
    OR v_line_balance<>p_balance OR v_line_quantity<>p_quantity OR v_line_remaining<>p_quantity THEN
  RAISE EXCEPTION 'replenishment reservation does not match the lender, product and exact quantity' USING ERRCODE='22023';
 END IF;
 INSERT INTO qr_sklad.project_replenishment_fulfilments(
  id,obligation_id,stock_balance_id,reservation_id,reservation_line_id,
  reservation_event_id,quantity,created_by
 ) VALUES(v_id,p_obligation,p_balance,p_reservation,p_reservation_line,
  p_reservation_event,p_quantity,p_actor);
 v_new_fulfilled:=v_fulfilled+p_quantity;
 UPDATE qr_sklad.project_replenishment_obligations
 SET fulfilled_quantity=v_new_fulfilled,
     status=CASE WHEN v_new_fulfilled=quantity THEN 'fulfilled' ELSE 'partially_fulfilled' END,
     fulfilled_at=CASE WHEN v_new_fulfilled=quantity THEN now() ELSE NULL END
 WHERE id=p_obligation;
 INSERT INTO qr_sklad.audit_log(actor_user_id,action,entity_type,entity_id,event_id,details)
 VALUES(p_actor,'project.reserve_replenished','project_replenishment_obligation',p_obligation,
  p_reservation_event,jsonb_build_object('fulfilment_id',v_id,'stock_balance_id',p_balance,
   'reservation_id',p_reservation,'reservation_line_id',p_reservation_line,'quantity',p_quantity));
 RETURN v_id;
END; $$;

REVOKE ALL ON FUNCTION qr_sklad.set_business_calendar_day(date,boolean,text,uuid) FROM PUBLIC;
REVOKE ALL ON FUNCTION qr_sklad.create_project_reserve_borrowing(uuid,uuid,uuid,numeric,text,uuid) FROM PUBLIC;
REVOKE ALL ON FUNCTION qr_sklad.record_project_replenishment_fulfilment(uuid,uuid,numeric,uuid,uuid,uuid,uuid) FROM PUBLIC;
COMMIT;
