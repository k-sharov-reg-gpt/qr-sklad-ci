-- QR-Sklad migration 0026: audited draft edits for project plan and BOM lines.
-- Additive only; migrations 0001-0025 are immutable.
BEGIN;

CREATE FUNCTION qr_sklad.update_project_plan_item(
 p_item uuid,p_line integer,p_stage_key text,p_title text,p_description text,
 p_sequence integer,p_start date,p_finish date,p_actor uuid
) RETURNS void LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,qr_sklad AS $$
DECLARE
 v_plan uuid; v_before jsonb;
BEGIN
 PERFORM 1 FROM qr_sklad.app_users WHERE id=p_actor AND is_active FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'plan editor is inactive' USING ERRCODE='P0001'; END IF;
 SELECT plan_version_id,jsonb_build_object(
   'line_no',line_no,'stage_key',stage_key,'title',title,'description',description,
   'sequence_no',sequence_no,'planned_start',planned_start,'planned_finish',planned_finish)
 INTO v_plan,v_before FROM qr_sklad.project_plan_items WHERE id=p_item FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'project plan item not found' USING ERRCODE='P0001'; END IF;
 PERFORM 1 FROM qr_sklad.project_plan_versions WHERE id=v_plan AND status='draft' FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'project plan items can only change while version is draft' USING ERRCODE='P0001'; END IF;
 IF p_line IS NULL OR p_line<=0 OR p_stage_key IS NULL OR p_stage_key !~ '^[a-z][a-z0-9_]{1,63}$'
    OR p_title IS NULL OR length(trim(p_title)) NOT BETWEEN 1 AND 200
    OR p_description IS NULL OR p_sequence IS NULL OR p_sequence<=0
    OR (p_start IS NOT NULL AND p_finish IS NOT NULL AND p_finish<p_start) THEN
  RAISE EXCEPTION 'invalid project plan item fields' USING ERRCODE='22023';
 END IF;
 UPDATE qr_sklad.project_plan_items SET line_no=p_line,stage_key=trim(p_stage_key),
  title=trim(p_title),description=p_description,sequence_no=p_sequence,
  planned_start=p_start,planned_finish=p_finish WHERE id=p_item;
 INSERT INTO qr_sklad.audit_log(actor_user_id,action,entity_type,entity_id,details)
 VALUES(p_actor,'project.plan_item_updated','project_plan_item',p_item,
  jsonb_build_object('before',v_before,'after',jsonb_build_object(
   'line_no',p_line,'stage_key',trim(p_stage_key),'title',trim(p_title),
   'description',p_description,'sequence_no',p_sequence,
   'planned_start',p_start,'planned_finish',p_finish)));
END; $$;

CREATE FUNCTION qr_sklad.delete_project_plan_item(p_item uuid,p_reason text,p_actor uuid)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,qr_sklad AS $$
DECLARE v_plan uuid; v_before jsonb;
BEGIN
 PERFORM 1 FROM qr_sklad.app_users WHERE id=p_actor AND is_active FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'plan editor is inactive' USING ERRCODE='P0001'; END IF;
 IF p_reason IS NULL OR length(trim(p_reason)) NOT BETWEEN 1 AND 1000 THEN
  RAISE EXCEPTION 'deletion reason is required' USING ERRCODE='22023';
 END IF;
 SELECT plan_version_id,to_jsonb(i) INTO v_plan,v_before
 FROM qr_sklad.project_plan_items i WHERE id=p_item FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'project plan item not found' USING ERRCODE='P0001'; END IF;
 PERFORM 1 FROM qr_sklad.project_plan_versions WHERE id=v_plan AND status='draft' FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'project plan items can only change while version is draft' USING ERRCODE='P0001'; END IF;
 DELETE FROM qr_sklad.project_plan_items WHERE id=p_item;
 INSERT INTO qr_sklad.audit_log(actor_user_id,action,entity_type,entity_id,details)
 VALUES(p_actor,'project.plan_item_deleted','project_plan_item',p_item,
  jsonb_build_object('reason',trim(p_reason),'before',v_before));
END; $$;

CREATE FUNCTION qr_sklad.update_bom_line(
 p_line_id uuid,p_line integer,p_product uuid,p_stage_key text,
 p_quantity numeric,p_notes text,p_actor uuid
) RETURNS void LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,qr_sklad AS $$
DECLARE
 v_bom uuid; v_plan uuid; v_precision integer; v_before jsonb;
BEGIN
 PERFORM 1 FROM qr_sklad.app_users WHERE id=p_actor AND is_active FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'BOM editor is inactive' USING ERRCODE='P0001'; END IF;
 SELECT l.bom_version_id,b.plan_version_id,to_jsonb(l)
 INTO v_bom,v_plan,v_before
 FROM qr_sklad.bom_lines l JOIN qr_sklad.bom_versions b ON b.id=l.bom_version_id
 WHERE l.id=p_line_id FOR UPDATE OF l,b;
 IF NOT FOUND THEN RAISE EXCEPTION 'BOM line not found' USING ERRCODE='P0001'; END IF;
 PERFORM 1 FROM qr_sklad.bom_versions WHERE id=v_bom AND status='draft' FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'BOM lines can only change while version is draft' USING ERRCODE='P0001'; END IF;
 SELECT quantity_precision INTO v_precision FROM qr_sklad.products WHERE id=p_product AND is_active FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'product not found or inactive' USING ERRCODE='P0001'; END IF;
 IF p_line IS NULL OR p_line<=0 OR p_quantity IS NULL OR p_quantity<=0
    OR p_quantity<>round(p_quantity,v_precision) OR p_notes IS NULL
    OR (p_stage_key IS NOT NULL AND NOT EXISTS(
       SELECT 1 FROM qr_sklad.project_plan_items
       WHERE plan_version_id=v_plan AND stage_key=p_stage_key)) THEN
  RAISE EXCEPTION 'invalid BOM line fields or stage key' USING ERRCODE='22023';
 END IF;
 UPDATE qr_sklad.bom_lines SET line_no=p_line,product_id=p_product,
  stage_key=p_stage_key,required_quantity=p_quantity,notes=p_notes WHERE id=p_line_id;
 INSERT INTO qr_sklad.audit_log(actor_user_id,action,entity_type,entity_id,details)
 VALUES(p_actor,'project.bom_line_updated','bom_line',p_line_id,
  jsonb_build_object('before',v_before,'after',jsonb_build_object(
   'line_no',p_line,'product_id',p_product,'stage_key',p_stage_key,
   'required_quantity',p_quantity,'notes',p_notes)));
END; $$;

CREATE FUNCTION qr_sklad.delete_bom_line(p_line_id uuid,p_reason text,p_actor uuid)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,qr_sklad AS $$
DECLARE v_bom uuid; v_before jsonb;
BEGIN
 PERFORM 1 FROM qr_sklad.app_users WHERE id=p_actor AND is_active FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'BOM editor is inactive' USING ERRCODE='P0001'; END IF;
 IF p_reason IS NULL OR length(trim(p_reason)) NOT BETWEEN 1 AND 1000 THEN
  RAISE EXCEPTION 'deletion reason is required' USING ERRCODE='22023';
 END IF;
 SELECT bom_version_id,to_jsonb(l) INTO v_bom,v_before
 FROM qr_sklad.bom_lines l WHERE id=p_line_id FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'BOM line not found' USING ERRCODE='P0001'; END IF;
 PERFORM 1 FROM qr_sklad.bom_versions WHERE id=v_bom AND status='draft' FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'BOM lines can only change while version is draft' USING ERRCODE='P0001'; END IF;
 DELETE FROM qr_sklad.bom_lines WHERE id=p_line_id;
 INSERT INTO qr_sklad.audit_log(actor_user_id,action,entity_type,entity_id,details)
 VALUES(p_actor,'project.bom_line_deleted','bom_line',p_line_id,
  jsonb_build_object('reason',trim(p_reason),'before',v_before));
END; $$;

REVOKE ALL ON FUNCTION qr_sklad.update_project_plan_item(uuid,integer,text,text,text,integer,date,date,uuid) FROM PUBLIC;
REVOKE ALL ON FUNCTION qr_sklad.delete_project_plan_item(uuid,text,uuid) FROM PUBLIC;
REVOKE ALL ON FUNCTION qr_sklad.update_bom_line(uuid,integer,uuid,text,numeric,text,uuid) FROM PUBLIC;
REVOKE ALL ON FUNCTION qr_sklad.delete_bom_line(uuid,text,uuid) FROM PUBLIC;
COMMIT;
