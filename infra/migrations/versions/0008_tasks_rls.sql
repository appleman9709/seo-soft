DO $$ DECLARE t text; BEGIN
 FOREACH t IN ARRAY ARRAY['seo_tasks','task_comments'] LOOP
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
CREATE POLICY scoped_update ON seo_tasks FOR UPDATE
USING (workspace_id=public.workspace_scope() AND project_id=public.project_scope() AND public.can_edit_project(workspace_id,project_id))
WITH CHECK (workspace_id=public.workspace_scope() AND project_id=public.project_scope() AND public.can_edit_project(workspace_id,project_id));
GRANT UPDATE(status,assignee_id,version,updated_at) ON seo_tasks TO seo_optimus_app;

-- Returns only eligibility of a named user in the caller's own authorized project.
CREATE FUNCTION public.task_assignee_allowed(w uuid, p uuid, candidate uuid)
RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,public
AS $$ SELECT $1=public.workspace_scope() AND $2=public.project_scope()
 AND public.can_edit_project($1,$2) AND EXISTS (
  SELECT 1 FROM public.memberships m JOIN public.users u ON u.id=m.user_id
  WHERE m.workspace_id=$1 AND m.user_id=$3 AND m.status='active' AND u.status='active'
    AND (m.role='owner' OR EXISTS (SELECT 1 FROM public.project_members pm
      WHERE pm.workspace_id=$1 AND pm.project_id=$2 AND pm.user_id=$3))
 ) $$;
REVOKE ALL ON FUNCTION public.task_assignee_allowed(uuid,uuid,uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.task_assignee_allowed(uuid,uuid,uuid) TO seo_optimus_app;
CREATE POLICY task_creator ON seo_tasks AS RESTRICTIVE FOR INSERT
WITH CHECK (created_by=public.actor_id() AND assignee_id IS NULL);
CREATE POLICY comment_author ON task_comments AS RESTRICTIVE FOR INSERT
WITH CHECK (author_id=public.actor_id());
CREATE POLICY task_assignee ON seo_tasks AS RESTRICTIVE FOR UPDATE
USING (true) WITH CHECK (assignee_id IS NULL OR public.task_assignee_allowed(workspace_id,project_id,assignee_id));
