CREATE TABLE gsc_inspections (
 id uuid PRIMARY KEY, workspace_id uuid NOT NULL, project_id uuid NOT NULL,
 integration_id uuid NOT NULL, job_id uuid NOT NULL, page_id uuid NOT NULL,
 inspected_at timestamptz, status varchar(24) NOT NULL,
 verdict varchar(40), coverage_state varchar(1024),
 google_canonical varchar(8192), user_canonical varchar(8192), result jsonb NOT NULL,
 created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
 UNIQUE(job_id,page_id),
 CHECK(status IN ('observed','unknown','deferred','already_reserved','error')),
 FOREIGN KEY(workspace_id,project_id,integration_id) REFERENCES gsc_grants(workspace_id,project_id,id),
 FOREIGN KEY(workspace_id,project_id,page_id) REFERENCES pages(workspace_id,project_id,id),
 FOREIGN KEY(workspace_id,project_id,job_id) REFERENCES jobs(workspace_id,project_id,id)
);
CREATE INDEX ix_gsc_inspection_page ON gsc_inspections(project_id,page_id,inspected_at);
ALTER TABLE gsc_inspections ENABLE ROW LEVEL SECURITY;
ALTER TABLE gsc_inspections FORCE ROW LEVEL SECURITY;
CREATE POLICY inspection_read ON gsc_inspections FOR SELECT USING (
 workspace_id=public.workspace_scope() AND project_id=public.project_scope()
 AND public.can_project(workspace_id,project_id)
);
CREATE POLICY inspection_write ON gsc_inspections FOR INSERT WITH CHECK (
 workspace_id=public.workspace_scope() AND project_id=public.project_scope()
 AND public.can_project(workspace_id,project_id) AND public.is_owner(workspace_id)
);
REVOKE ALL ON gsc_inspections FROM PUBLIC;
GRANT SELECT,INSERT ON gsc_inspections TO seo_optimus_app;
GRANT SELECT ON gsc_inspections TO seo_optimus_backup;
ALTER TABLE gsc_inspections OWNER TO seo_optimus_migrate;
