-- QR-Sklad migration 0023: explicit project stock-box ownership.
-- Additive only; migrations 0001-0022 are immutable.
BEGIN;

INSERT INTO qr_sklad.permissions(permission_key,description)
VALUES ('project.box.manage','Assign and release physical bin locations as project stock boxes')
ON CONFLICT(permission_key) DO NOTHING;
INSERT INTO qr_sklad.role_permissions(role_id,permission_id)
SELECT r.id,p.id FROM qr_sklad.roles r CROSS JOIN qr_sklad.permissions p
WHERE r.role_key='admin' AND p.permission_key='project.box.manage'
ON CONFLICT DO NOTHING;

CREATE TABLE qr_sklad.project_stock_boxes (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 project_id uuid NOT NULL REFERENCES qr_sklad.projects(id) ON DELETE RESTRICT,
 location_id uuid NOT NULL REFERENCES qr_sklad.locations(id) ON DELETE RESTRICT,
 status text NOT NULL DEFAULT 'active' CHECK(status IN ('active','released')),
 assigned_by uuid NOT NULL REFERENCES qr_sklad.app_users(id) ON DELETE RESTRICT,
 assigned_at timestamptz NOT NULL DEFAULT now(),
 assignment_notes text NOT NULL DEFAULT '',
 released_by uuid REFERENCES qr_sklad.app_users(id) ON DELETE RESTRICT,
 released_at timestamptz,
 release_notes text,
 CHECK((status='active' AND released_by IS NULL AND released_at IS NULL AND release_notes IS NULL)
    OR (status='released' AND released_by IS NOT NULL AND released_at IS NOT NULL
        AND length(trim(coalesce(release_notes,'')))>0))
);
CREATE UNIQUE INDEX ux_project_stock_boxes_active_location
 ON qr_sklad.project_stock_boxes(location_id) WHERE status='active';
CREATE INDEX ix_project_stock_boxes_project
 ON qr_sklad.project_stock_boxes(project_id,status,assigned_at DESC);

CREATE FUNCTION qr_sklad.assign_project_stock_box(p_project uuid,p_location uuid,p_notes text,p_actor uuid)
RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,qr_sklad AS $$
DECLARE v_id uuid:=gen_random_uuid(); v_type text;
BEGIN
 PERFORM 1 FROM qr_sklad.app_users WHERE id=p_actor AND is_active FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'assignment actor is inactive' USING ERRCODE='P0001'; END IF;
 PERFORM 1 FROM qr_sklad.projects WHERE id=p_project FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'project does not exist' USING ERRCODE='P0001'; END IF;
 SELECT location_type INTO v_type FROM qr_sklad.locations
 WHERE id=p_location AND is_active FOR UPDATE;
 IF NOT FOUND OR v_type<>'bin' THEN
  RAISE EXCEPTION 'only an active physical bin can be assigned as a project box' USING ERRCODE='P0001';
 END IF;
 IF EXISTS(SELECT 1 FROM qr_sklad.project_stock_boxes WHERE location_id=p_location AND status='active') THEN
  RAISE EXCEPTION 'location is already assigned to an active project box' USING ERRCODE='23505';
 END IF;
 INSERT INTO qr_sklad.project_stock_boxes(id,project_id,location_id,assigned_by,assignment_notes)
 VALUES(v_id,p_project,p_location,p_actor,coalesce(trim(p_notes),'')); 
 INSERT INTO qr_sklad.audit_log(actor_user_id,action,entity_type,entity_id,details)
 VALUES(p_actor,'project.stock_box_assigned','project_stock_box',v_id,
  jsonb_build_object('project_id',p_project,'location_id',p_location,'notes',coalesce(trim(p_notes),'')));
 RETURN v_id;
END; $$;

CREATE FUNCTION qr_sklad.release_project_stock_box(p_box uuid,p_notes text,p_actor uuid)
RETURNS void LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,qr_sklad AS $$
DECLARE v_project uuid; v_location uuid;
BEGIN
 PERFORM 1 FROM qr_sklad.app_users WHERE id=p_actor AND is_active FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'release actor is inactive' USING ERRCODE='P0001'; END IF;
 IF p_notes IS NULL OR length(trim(p_notes)) NOT BETWEEN 1 AND 1000 THEN
  RAISE EXCEPTION 'release reason is required' USING ERRCODE='22023';
 END IF;
 UPDATE qr_sklad.project_stock_boxes SET status='released',released_by=p_actor,
  released_at=now(),release_notes=trim(p_notes)
 WHERE id=p_box AND status='active'
 RETURNING project_id,location_id INTO v_project,v_location;
 IF NOT FOUND THEN RAISE EXCEPTION 'only an active project stock box can be released' USING ERRCODE='P0001'; END IF;
 INSERT INTO qr_sklad.audit_log(actor_user_id,action,entity_type,entity_id,details)
 VALUES(p_actor,'project.stock_box_released','project_stock_box',p_box,
  jsonb_build_object('project_id',v_project,'location_id',v_location,'notes',trim(p_notes)));
END; $$;

REVOKE ALL ON FUNCTION qr_sklad.assign_project_stock_box(uuid,uuid,text,uuid) FROM PUBLIC;
REVOKE ALL ON FUNCTION qr_sklad.release_project_stock_box(uuid,text,uuid) FROM PUBLIC;
COMMIT;
