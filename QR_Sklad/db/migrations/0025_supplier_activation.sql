-- QR-Sklad migration 0025: reversible supplier activation lifecycle.
-- Additive only; migrations 0001-0024 are immutable.
BEGIN;

CREATE FUNCTION qr_sklad.set_supplier_active(
 p_supplier uuid,p_is_active boolean,p_reason text,p_actor uuid
) RETURNS void LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,qr_sklad AS $$
DECLARE v_before boolean;
BEGIN
 PERFORM 1 FROM qr_sklad.app_users WHERE id=p_actor AND is_active FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'supplier editor is inactive' USING ERRCODE='P0001'; END IF;
 IF p_is_active IS NULL OR p_reason IS NULL OR length(trim(p_reason)) NOT BETWEEN 1 AND 1000 THEN
  RAISE EXCEPTION 'supplier status and a reason are required' USING ERRCODE='22023';
 END IF;
 SELECT is_active INTO v_before FROM qr_sklad.suppliers WHERE id=p_supplier FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'supplier not found' USING ERRCODE='P0001'; END IF;
 UPDATE qr_sklad.suppliers SET is_active=p_is_active,updated_at=now() WHERE id=p_supplier;
 INSERT INTO qr_sklad.audit_log(actor_user_id,action,entity_type,entity_id,details)
 VALUES(p_actor,'supplier.activation_changed','supplier',p_supplier,
  jsonb_build_object('was_active',v_before,'is_active',p_is_active,'reason',trim(p_reason)));
END; $$;

REVOKE ALL ON FUNCTION qr_sklad.set_supplier_active(uuid,boolean,text,uuid) FROM PUBLIC;
COMMIT;
