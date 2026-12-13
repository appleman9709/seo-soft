-- Selection, observations and grouped issues are append-only for runtime.
DO $$ DECLARE t text; BEGIN
 FOREACH t IN ARRAY ARRAY['audit_runs','audit_findings','audit_issues'] LOOP
  EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY',t);
  EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY',t);
  EXECUTE format('CREATE POLICY scoped_read ON %I FOR SELECT USING (workspace_id=public.workspace_scope() AND project_id=public.project_scope() AND public.can_project(workspace_id,project_id))',t);
  EXECUTE format('CREATE POLICY scoped_insert ON %I FOR INSERT WITH CHECK (workspace_id=public.workspace_scope() AND project_id=public.project_scope() AND public.can_edit_project(workspace_id,project_id))',t);
  EXECUTE format('REVOKE ALL ON %I FROM PUBLIC',t);
  EXECUTE format('GRANT SELECT,INSERT ON %I TO seo_optimus_app',t);
  EXECUTE format('GRANT SELECT ON %I TO seo_optimus_backup',t);
  EXECUTE format('ALTER TABLE %I OWNER TO seo_optimus_migrate',t);
 END LOOP;
END $$;
