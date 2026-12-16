-- QR-Sklad migration 0018: versioned projects, plans and BOM approvals.
-- Additive only; migrations 0001-0017 are immutable.
BEGIN;

INSERT INTO qr_sklad.permissions(permission_key,description) VALUES
 ('project.plan.prepare','Prepare project plans and plan versions'),
 ('project.plan.review','Perform technical review of project plans'),
 ('project.plan.approve','Approve project plan versions'),
 ('project.bom.prepare','Prepare project BOM versions and lines'),
 ('project.bom.review','Perform technical review of project BOM versions'),
 ('project.bom.approve','Approve project BOM versions')
ON CONFLICT(permission_key) DO NOTHING;

CREATE TABLE qr_sklad.projects (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 project_code text NOT NULL UNIQUE CHECK(length(trim(project_code)) BETWEEN 1 AND 64),
 name text NOT NULL CHECK(length(trim(name)) BETWEEN 1 AND 200),
 description text NOT NULL DEFAULT '',
 status text NOT NULL DEFAULT 'draft'
   CHECK(status IN ('draft','active','on_hold','completed','cancelled')),
 created_by uuid NOT NULL REFERENCES qr_sklad.app_users(id) ON DELETE RESTRICT,
 created_at timestamptz NOT NULL DEFAULT now(),
 updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ix_projects_status ON qr_sklad.projects(status,updated_at DESC);

CREATE TABLE qr_sklad.project_plan_versions (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 project_id uuid NOT NULL REFERENCES qr_sklad.projects(id) ON DELETE RESTRICT,
 version_no integer NOT NULL CHECK(version_no>0),
 status text NOT NULL DEFAULT 'draft'
   CHECK(status IN ('draft','submitted','technical_approved','rejected','approved','superseded')),
 title text NOT NULL CHECK(length(trim(title)) BETWEEN 1 AND 200),
 summary text NOT NULL DEFAULT '',
 source_version_id uuid REFERENCES qr_sklad.project_plan_versions(id) ON DELETE RESTRICT,
 created_by uuid NOT NULL REFERENCES qr_sklad.app_users(id) ON DELETE RESTRICT,
 created_at timestamptz NOT NULL DEFAULT now(),
 submitted_at timestamptz,
 technical_reviewed_by uuid REFERENCES qr_sklad.app_users(id) ON DELETE RESTRICT,
 technical_reviewed_at timestamptz,
 technical_review_notes text,
 approved_by uuid REFERENCES qr_sklad.app_users(id) ON DELETE RESTRICT,
 approved_at timestamptz,
 UNIQUE(project_id,version_no),
 CHECK((status NOT IN ('approved','superseded')) OR approved_at IS NOT NULL),
 CHECK((status NOT IN ('technical_approved','approved','superseded','rejected')) OR technical_reviewed_at IS NOT NULL)
);
CREATE INDEX ix_project_plan_versions_project ON qr_sklad.project_plan_versions(project_id,version_no DESC);
CREATE UNIQUE INDEX ux_project_single_approved_plan ON qr_sklad.project_plan_versions(project_id) WHERE status='approved';

CREATE TABLE qr_sklad.project_plan_items (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 plan_version_id uuid NOT NULL REFERENCES qr_sklad.project_plan_versions(id) ON DELETE RESTRICT,
 line_no integer NOT NULL CHECK(line_no>0),
 stage_key text NOT NULL CHECK(stage_key ~ '^[a-z][a-z0-9_]{1,63}$'),
 title text NOT NULL CHECK(length(trim(title)) BETWEEN 1 AND 200),
 description text NOT NULL DEFAULT '',
 sequence_no integer NOT NULL DEFAULT 1 CHECK(sequence_no>0),
 planned_start date,
 planned_finish date,
 created_at timestamptz NOT NULL DEFAULT now(),
 UNIQUE(plan_version_id,line_no),
 UNIQUE(plan_version_id,stage_key),
 CHECK(planned_finish IS NULL OR planned_start IS NULL OR planned_finish>=planned_start)
);
CREATE INDEX ix_project_plan_items_version ON qr_sklad.project_plan_items(plan_version_id,sequence_no,line_no);

CREATE TABLE qr_sklad.bom_versions (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 project_id uuid NOT NULL REFERENCES qr_sklad.projects(id) ON DELETE RESTRICT,
 plan_version_id uuid NOT NULL REFERENCES qr_sklad.project_plan_versions(id) ON DELETE RESTRICT,
 version_no integer NOT NULL CHECK(version_no>0),
 status text NOT NULL DEFAULT 'draft'
   CHECK(status IN ('draft','submitted','technical_approved','rejected','approved','superseded')),
 title text NOT NULL CHECK(length(trim(title)) BETWEEN 1 AND 200),
 source_version_id uuid REFERENCES qr_sklad.bom_versions(id) ON DELETE RESTRICT,
 created_by uuid NOT NULL REFERENCES qr_sklad.app_users(id) ON DELETE RESTRICT,
 created_at timestamptz NOT NULL DEFAULT now(),
 submitted_at timestamptz,
 technical_reviewed_by uuid REFERENCES qr_sklad.app_users(id) ON DELETE RESTRICT,
 technical_reviewed_at timestamptz,
 technical_review_notes text,
 approved_by uuid REFERENCES qr_sklad.app_users(id) ON DELETE RESTRICT,
 approved_at timestamptz,
 UNIQUE(project_id,version_no),
 CHECK((status NOT IN ('approved','superseded')) OR approved_at IS NOT NULL),
 CHECK((status NOT IN ('technical_approved','approved','superseded','rejected')) OR technical_reviewed_at IS NOT NULL)
);
CREATE INDEX ix_bom_versions_project ON qr_sklad.bom_versions(project_id,version_no DESC);
CREATE UNIQUE INDEX ux_project_single_approved_bom ON qr_sklad.bom_versions(project_id) WHERE status='approved';

CREATE TABLE qr_sklad.bom_lines (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 bom_version_id uuid NOT NULL REFERENCES qr_sklad.bom_versions(id) ON DELETE RESTRICT,
 line_no integer NOT NULL CHECK(line_no>0),
 product_id uuid NOT NULL REFERENCES qr_sklad.products(id) ON DELETE RESTRICT,
 stage_key text,
 required_quantity numeric(20,6) NOT NULL CHECK(required_quantity>0),
 notes text NOT NULL DEFAULT '',
 created_at timestamptz NOT NULL DEFAULT now(),
 UNIQUE(bom_version_id,line_no),
 CHECK(stage_key IS NULL OR stage_key ~ '^[a-z][a-z0-9_]{1,63}$')
);
CREATE INDEX ix_bom_lines_version ON qr_sklad.bom_lines(bom_version_id,line_no);
CREATE INDEX ix_bom_lines_product ON qr_sklad.bom_lines(product_id);

CREATE FUNCTION qr_sklad.guard_project_plan_item_draft() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE v_status text; v_id uuid;
BEGIN
 v_id:=CASE WHEN TG_OP='DELETE' THEN OLD.plan_version_id ELSE NEW.plan_version_id END;
 SELECT status INTO v_status FROM qr_sklad.project_plan_versions WHERE id=v_id FOR SHARE;
 IF v_status IS DISTINCT FROM 'draft' THEN
  RAISE EXCEPTION 'project plan items can only change while version is draft' USING ERRCODE='55000';
 END IF;
 IF TG_OP='DELETE' THEN RETURN OLD; END IF;
 RETURN NEW;
END; $$;
CREATE TRIGGER trg_project_plan_items_draft
 BEFORE INSERT OR UPDATE OR DELETE ON qr_sklad.project_plan_items
 FOR EACH ROW EXECUTE FUNCTION qr_sklad.guard_project_plan_item_draft();

CREATE FUNCTION qr_sklad.guard_bom_line_draft() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE v_status text; v_id uuid;
BEGIN
 v_id:=CASE WHEN TG_OP='DELETE' THEN OLD.bom_version_id ELSE NEW.bom_version_id END;
 SELECT status INTO v_status FROM qr_sklad.bom_versions WHERE id=v_id FOR SHARE;
 IF v_status IS DISTINCT FROM 'draft' THEN
  RAISE EXCEPTION 'BOM lines can only change while version is draft' USING ERRCODE='55000';
 END IF;
 IF TG_OP='DELETE' THEN RETURN OLD; END IF;
 RETURN NEW;
END; $$;
CREATE TRIGGER trg_bom_lines_draft
 BEFORE INSERT OR UPDATE OR DELETE ON qr_sklad.bom_lines
 FOR EACH ROW EXECUTE FUNCTION qr_sklad.guard_bom_line_draft();

CREATE FUNCTION qr_sklad.create_project(p_code text,p_name text,p_description text,p_actor uuid)
RETURNS uuid LANGUAGE plpgsql AS $$
DECLARE v_id uuid:=gen_random_uuid();
BEGIN
 PERFORM 1 FROM qr_sklad.app_users WHERE id=p_actor AND is_active FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'actor is inactive' USING ERRCODE='P0001'; END IF;
 IF p_code IS NULL OR length(trim(p_code)) NOT BETWEEN 1 AND 64
  OR p_name IS NULL OR length(trim(p_name)) NOT BETWEEN 1 AND 200 THEN
  RAISE EXCEPTION 'project code and name are required' USING ERRCODE='22023'; END IF;
 INSERT INTO qr_sklad.projects(id,project_code,name,description,created_by)
 VALUES(v_id,trim(p_code),trim(p_name),coalesce(p_description,''),p_actor);
 INSERT INTO qr_sklad.audit_log(actor_user_id,action,entity_type,entity_id,details)
 VALUES(p_actor,'project.created','project',v_id,jsonb_build_object('project_code',trim(p_code)));
 RETURN v_id;
END; $$;

CREATE FUNCTION qr_sklad.create_project_plan_version(p_project uuid,p_title text,p_summary text,p_actor uuid)
RETURNS uuid LANGUAGE plpgsql AS $$
DECLARE v_id uuid:=gen_random_uuid(); v_source uuid; v_version integer;
BEGIN
 PERFORM 1 FROM qr_sklad.app_users WHERE id=p_actor AND is_active FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'actor is inactive' USING ERRCODE='P0001'; END IF;
 PERFORM 1 FROM qr_sklad.projects WHERE id=p_project FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'project not found' USING ERRCODE='P0001'; END IF;
 SELECT id INTO v_source FROM qr_sklad.project_plan_versions
  WHERE project_id=p_project AND status='approved' ORDER BY version_no DESC LIMIT 1;
 SELECT coalesce(max(version_no),0)+1 INTO v_version FROM qr_sklad.project_plan_versions WHERE project_id=p_project;
 INSERT INTO qr_sklad.project_plan_versions(id,project_id,version_no,title,summary,source_version_id,created_by)
 VALUES(v_id,p_project,v_version,trim(p_title),coalesce(p_summary,''),v_source,p_actor);
 INSERT INTO qr_sklad.audit_log(actor_user_id,action,entity_type,entity_id,details)
 VALUES(p_actor,'project.plan_version_created','project_plan_version',v_id,
  jsonb_build_object('project_id',p_project,'version_no',v_version,'source_version_id',v_source));
 RETURN v_id;
END; $$;

CREATE FUNCTION qr_sklad.add_project_plan_item(p_plan uuid,p_line integer,p_stage_key text,p_title text,
 p_description text,p_sequence integer,p_start date,p_finish date,p_actor uuid)
RETURNS uuid LANGUAGE plpgsql AS $$
DECLARE v_id uuid:=gen_random_uuid();
BEGIN
 PERFORM 1 FROM qr_sklad.app_users WHERE id=p_actor AND is_active FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'actor is inactive' USING ERRCODE='P0001'; END IF;
 IF p_title IS NULL OR length(trim(p_title)) NOT BETWEEN 1 AND 200 OR p_line<=0 OR p_sequence<=0 THEN
  RAISE EXCEPTION 'valid plan item title, line and sequence are required' USING ERRCODE='22023'; END IF;
 INSERT INTO qr_sklad.project_plan_items(id,plan_version_id,line_no,stage_key,title,description,sequence_no,planned_start,planned_finish)
 VALUES(v_id,p_plan,p_line,p_stage_key,trim(p_title),coalesce(p_description,''),p_sequence,p_start,p_finish);
 INSERT INTO qr_sklad.audit_log(actor_user_id,action,entity_type,entity_id,details)
 VALUES(p_actor,'project.plan_item_added','project_plan_item',v_id,jsonb_build_object('plan_version_id',p_plan,'stage_key',p_stage_key));
 RETURN v_id;
END; $$;

CREATE FUNCTION qr_sklad.submit_project_plan(p_plan uuid,p_actor uuid)
RETURNS void LANGUAGE plpgsql AS $$
BEGIN
 PERFORM 1 FROM qr_sklad.app_users WHERE id=p_actor AND is_active FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'actor is inactive' USING ERRCODE='P0001'; END IF;
 PERFORM 1 FROM qr_sklad.project_plan_versions WHERE id=p_plan AND status='draft' FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'only a draft project plan can be submitted' USING ERRCODE='P0001'; END IF;
 IF NOT EXISTS(SELECT 1 FROM qr_sklad.project_plan_items WHERE plan_version_id=p_plan) THEN
  RAISE EXCEPTION 'project plan requires at least one item' USING ERRCODE='22023'; END IF;
 UPDATE qr_sklad.project_plan_versions SET status='submitted',submitted_at=now() WHERE id=p_plan;
 INSERT INTO qr_sklad.audit_log(actor_user_id,action,entity_type,entity_id,details)
 VALUES(p_actor,'project.plan_submitted','project_plan_version',p_plan,'{}');
END; $$;

CREATE FUNCTION qr_sklad.review_project_plan(p_plan uuid,p_approved boolean,p_notes text,p_actor uuid)
RETURNS void LANGUAGE plpgsql AS $$
BEGIN
 PERFORM 1 FROM qr_sklad.app_users WHERE id=p_actor AND is_active FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'actor is inactive' USING ERRCODE='P0001'; END IF;
 IF p_approved IS NULL OR (NOT p_approved AND length(trim(coalesce(p_notes,'')))=0) THEN
  RAISE EXCEPTION 'review decision and rejection reason are required' USING ERRCODE='22023'; END IF;
 PERFORM 1 FROM qr_sklad.project_plan_versions WHERE id=p_plan AND status='submitted' FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'only a submitted project plan can be reviewed' USING ERRCODE='P0001'; END IF;
 UPDATE qr_sklad.project_plan_versions SET status=CASE WHEN p_approved THEN 'technical_approved' ELSE 'rejected' END,
  technical_reviewed_by=p_actor,technical_reviewed_at=now(),technical_review_notes=coalesce(p_notes,'')
 WHERE id=p_plan;
 INSERT INTO qr_sklad.audit_log(actor_user_id,action,entity_type,entity_id,details)
 VALUES(p_actor,'project.plan_technical_reviewed','project_plan_version',p_plan,
  jsonb_build_object('approved',p_approved,'notes',coalesce(p_notes,'')));
END; $$;

CREATE FUNCTION qr_sklad.approve_project_plan(p_plan uuid,p_actor uuid)
RETURNS void LANGUAGE plpgsql AS $$
DECLARE v_project uuid;
BEGIN
 PERFORM 1 FROM qr_sklad.app_users WHERE id=p_actor AND is_active FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'actor is inactive' USING ERRCODE='P0001'; END IF;
 SELECT project_id INTO v_project FROM qr_sklad.project_plan_versions WHERE id=p_plan AND status='technical_approved' FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'only technically approved project plan can be approved' USING ERRCODE='P0001'; END IF;
 UPDATE qr_sklad.project_plan_versions SET status='superseded'
  WHERE project_id=v_project AND status='approved';
 UPDATE qr_sklad.project_plan_versions SET status='approved',approved_by=p_actor,approved_at=now() WHERE id=p_plan;
 INSERT INTO qr_sklad.audit_log(actor_user_id,action,entity_type,entity_id,details)
 VALUES(p_actor,'project.plan_approved','project_plan_version',p_plan,jsonb_build_object('project_id',v_project));
END; $$;

CREATE FUNCTION qr_sklad.create_bom_version(p_project uuid,p_plan uuid,p_title text,p_actor uuid)
RETURNS uuid LANGUAGE plpgsql AS $$
DECLARE v_id uuid:=gen_random_uuid(); v_version integer; v_source uuid;
BEGIN
 PERFORM 1 FROM qr_sklad.app_users WHERE id=p_actor AND is_active FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'actor is inactive' USING ERRCODE='P0001'; END IF;
 PERFORM 1 FROM qr_sklad.project_plan_versions WHERE id=p_plan AND project_id=p_project AND status='approved' FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'BOM must reference an approved plan version of the same project' USING ERRCODE='P0001'; END IF;
 PERFORM 1 FROM qr_sklad.projects WHERE id=p_project FOR UPDATE;
 SELECT id INTO v_source FROM qr_sklad.bom_versions WHERE project_id=p_project AND status='approved' ORDER BY version_no DESC LIMIT 1;
 SELECT coalesce(max(version_no),0)+1 INTO v_version FROM qr_sklad.bom_versions WHERE project_id=p_project;
 INSERT INTO qr_sklad.bom_versions(id,project_id,plan_version_id,version_no,title,source_version_id,created_by)
 VALUES(v_id,p_project,p_plan,v_version,trim(p_title),v_source,p_actor);
 INSERT INTO qr_sklad.audit_log(actor_user_id,action,entity_type,entity_id,details)
 VALUES(p_actor,'project.bom_version_created','bom_version',v_id,
  jsonb_build_object('project_id',p_project,'plan_version_id',p_plan,'version_no',v_version));
 RETURN v_id;
END; $$;

CREATE FUNCTION qr_sklad.add_bom_line(p_bom uuid,p_line integer,p_product uuid,p_stage_key text,
 p_quantity numeric,p_notes text,p_actor uuid)
RETURNS uuid LANGUAGE plpgsql AS $$
DECLARE v_id uuid:=gen_random_uuid(); v_precision integer; v_plan uuid;
BEGIN
 PERFORM 1 FROM qr_sklad.app_users WHERE id=p_actor AND is_active FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'actor is inactive' USING ERRCODE='P0001'; END IF;
 SELECT bv.plan_version_id INTO v_plan FROM qr_sklad.bom_versions bv WHERE bv.id=p_bom AND bv.status='draft' FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'BOM lines can only be added to a draft version' USING ERRCODE='P0001'; END IF;
 SELECT quantity_precision INTO v_precision FROM qr_sklad.products WHERE id=p_product AND is_active;
 IF NOT FOUND THEN RAISE EXCEPTION 'product not found or inactive' USING ERRCODE='P0001'; END IF;
 IF p_quantity IS NULL OR p_quantity<=0 OR p_quantity<>round(p_quantity,v_precision) THEN
  RAISE EXCEPTION 'BOM quantity must be positive and match product precision' USING ERRCODE='22023'; END IF;
 IF p_stage_key IS NOT NULL AND NOT EXISTS(SELECT 1 FROM qr_sklad.project_plan_items
   WHERE plan_version_id=v_plan AND stage_key=p_stage_key) THEN
  RAISE EXCEPTION 'BOM stage_key must exist in the referenced approved plan' USING ERRCODE='22023'; END IF;
 INSERT INTO qr_sklad.bom_lines(id,bom_version_id,line_no,product_id,stage_key,required_quantity,notes)
 VALUES(v_id,p_bom,p_line,p_product,p_stage_key,p_quantity,coalesce(p_notes,''));
 INSERT INTO qr_sklad.audit_log(actor_user_id,action,entity_type,entity_id,details)
 VALUES(p_actor,'project.bom_line_added','bom_line',v_id,jsonb_build_object('bom_version_id',p_bom,'product_id',p_product,'quantity',p_quantity));
 RETURN v_id;
END; $$;

CREATE FUNCTION qr_sklad.submit_bom_version(p_bom uuid,p_actor uuid)
RETURNS void LANGUAGE plpgsql AS $$
BEGIN
 PERFORM 1 FROM qr_sklad.app_users WHERE id=p_actor AND is_active FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'actor is inactive' USING ERRCODE='P0001'; END IF;
 PERFORM 1 FROM qr_sklad.bom_versions WHERE id=p_bom AND status='draft' FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'only a draft BOM can be submitted' USING ERRCODE='P0001'; END IF;
 IF NOT EXISTS(SELECT 1 FROM qr_sklad.bom_lines WHERE bom_version_id=p_bom) THEN
  RAISE EXCEPTION 'BOM requires at least one line' USING ERRCODE='22023'; END IF;
 UPDATE qr_sklad.bom_versions SET status='submitted',submitted_at=now() WHERE id=p_bom;
 INSERT INTO qr_sklad.audit_log(actor_user_id,action,entity_type,entity_id,details)
 VALUES(p_actor,'project.bom_submitted','bom_version',p_bom,'{}');
END; $$;

CREATE FUNCTION qr_sklad.review_bom_version(p_bom uuid,p_approved boolean,p_notes text,p_actor uuid)
RETURNS void LANGUAGE plpgsql AS $$
BEGIN
 PERFORM 1 FROM qr_sklad.app_users WHERE id=p_actor AND is_active FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'actor is inactive' USING ERRCODE='P0001'; END IF;
 IF p_approved IS NULL OR (NOT p_approved AND length(trim(coalesce(p_notes,'')))=0) THEN
  RAISE EXCEPTION 'review decision and rejection reason are required' USING ERRCODE='22023'; END IF;
 PERFORM 1 FROM qr_sklad.bom_versions WHERE id=p_bom AND status='submitted' FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'only a submitted BOM can be reviewed' USING ERRCODE='P0001'; END IF;
 UPDATE qr_sklad.bom_versions SET status=CASE WHEN p_approved THEN 'technical_approved' ELSE 'rejected' END,
  technical_reviewed_by=p_actor,technical_reviewed_at=now(),technical_review_notes=coalesce(p_notes,'')
 WHERE id=p_bom;
 INSERT INTO qr_sklad.audit_log(actor_user_id,action,entity_type,entity_id,details)
 VALUES(p_actor,'project.bom_technical_reviewed','bom_version',p_bom,
  jsonb_build_object('approved',p_approved,'notes',coalesce(p_notes,'')));
END; $$;

CREATE FUNCTION qr_sklad.approve_bom_version(p_bom uuid,p_actor uuid)
RETURNS void LANGUAGE plpgsql AS $$
DECLARE v_project uuid;
BEGIN
 PERFORM 1 FROM qr_sklad.app_users WHERE id=p_actor AND is_active FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'actor is inactive' USING ERRCODE='P0001'; END IF;
 SELECT project_id INTO v_project FROM qr_sklad.bom_versions WHERE id=p_bom AND status='technical_approved' FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'only technically approved BOM can be approved' USING ERRCODE='P0001'; END IF;
 UPDATE qr_sklad.bom_versions SET status='superseded' WHERE project_id=v_project AND status='approved';
 UPDATE qr_sklad.bom_versions SET status='approved',approved_by=p_actor,approved_at=now() WHERE id=p_bom;
 INSERT INTO qr_sklad.audit_log(actor_user_id,action,entity_type,entity_id,details)
 VALUES(p_actor,'project.bom_approved','bom_version',p_bom,jsonb_build_object('project_id',v_project));
END; $$;

COMMIT;
