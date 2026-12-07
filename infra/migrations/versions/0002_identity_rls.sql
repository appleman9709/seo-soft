-- Helpers accept only identifiers. No dynamic SQL, no writes, no public execution.
-- The local operator owns these narrowly scoped functions to avoid RLS recursion.
CREATE FUNCTION public.actor_id() RETURNS uuid LANGUAGE sql STABLE
AS $$ SELECT nullif(current_setting('app.actor_id', true),'')::uuid $$;
CREATE FUNCTION public.workspace_scope() RETURNS uuid LANGUAGE sql STABLE
AS $$ SELECT nullif(current_setting('app.workspace_id', true),'')::uuid $$;
CREATE FUNCTION public.project_scope() RETURNS uuid LANGUAGE sql STABLE
AS $$ SELECT nullif(current_setting('app.project_id', true),'')::uuid $$;

CREATE FUNCTION public.is_owner(w uuid) RETURNS boolean LANGUAGE sql STABLE
SECURITY DEFINER SET search_path = pg_catalog, public
AS $$ SELECT EXISTS (
 SELECT 1 FROM public.workspaces w JOIN public.users u ON u.id=w.owner_id
 WHERE w.id=$1 AND w.owner_id=public.actor_id() AND w.status='active' AND u.status='active'
) $$;
CREATE FUNCTION public.can_workspace(w uuid) RETURNS boolean LANGUAGE sql STABLE
SECURITY DEFINER SET search_path = pg_catalog, public
AS $$ SELECT EXISTS (
 SELECT 1 FROM public.memberships m JOIN public.users u ON u.id=m.user_id
 JOIN public.workspaces w ON w.id=m.workspace_id
 WHERE m.workspace_id=$1 AND m.user_id=public.actor_id()
 AND m.status='active' AND u.status='active' AND w.status='active'
) $$;
CREATE FUNCTION public.can_project(w uuid, p uuid) RETURNS boolean LANGUAGE sql STABLE
SECURITY DEFINER SET search_path = pg_catalog, public
AS $$ SELECT public.can_workspace(w) AND EXISTS (
 SELECT 1 FROM public.projects p WHERE p.id=$2 AND p.workspace_id=$1
 AND p.status='active' AND p.deleted_at IS NULL
 AND (public.is_owner($1) OR EXISTS (
 SELECT 1 FROM public.project_members m WHERE m.workspace_id=$1
 AND m.project_id=$2 AND m.user_id=public.actor_id()))
) $$;

CREATE FUNCTION public.project_workspace(p uuid) RETURNS uuid LANGUAGE sql STABLE
SECURITY DEFINER SET search_path = pg_catalog, public
AS $$ SELECT workspace_id FROM public.projects WHERE id=$1 AND public.can_project(workspace_id,id) $$;
REVOKE ALL ON FUNCTION public.project_workspace(uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.project_workspace(uuid) TO seo_optimus_app, seo_optimus_backup;

ALTER TABLE users ENABLE ROW LEVEL SECURITY;
ALTER TABLE users FORCE ROW LEVEL SECURITY;
CREATE POLICY users_self ON users USING (id=public.actor_id()) WITH CHECK (id=public.actor_id() AND status='active');

ALTER TABLE workspaces ENABLE ROW LEVEL SECURITY;
ALTER TABLE workspaces FORCE ROW LEVEL SECURITY;
CREATE POLICY workspace_read ON workspaces FOR SELECT USING (public.can_workspace(id) OR (owner_id=public.actor_id() AND status='active'));
CREATE POLICY workspace_create ON workspaces FOR INSERT WITH CHECK (owner_id=public.actor_id() AND status='active');
CREATE POLICY workspace_update ON workspaces FOR UPDATE USING (id=public.workspace_scope() AND public.is_owner(id)) WITH CHECK (owner_id=public.actor_id() AND id=public.workspace_scope());

ALTER TABLE memberships ENABLE ROW LEVEL SECURITY;
ALTER TABLE memberships FORCE ROW LEVEL SECURITY;
CREATE POLICY membership_read ON memberships FOR SELECT USING (workspace_id=public.workspace_scope() AND (public.is_owner(workspace_id) OR (public.can_workspace(workspace_id) AND user_id=public.actor_id())));
CREATE POLICY membership_create ON memberships FOR INSERT WITH CHECK (workspace_id=public.workspace_scope() AND public.is_owner(workspace_id));
CREATE POLICY membership_update ON memberships FOR UPDATE USING (workspace_id=public.workspace_scope() AND public.is_owner(workspace_id)) WITH CHECK (workspace_id=public.workspace_scope() AND public.is_owner(workspace_id));

ALTER TABLE projects ENABLE ROW LEVEL SECURITY;
ALTER TABLE projects FORCE ROW LEVEL SECURITY;
CREATE POLICY project_read ON projects FOR SELECT USING (workspace_id=public.workspace_scope() AND (public.can_project(workspace_id,id) OR public.is_owner(workspace_id)));
CREATE POLICY project_create ON projects FOR INSERT WITH CHECK (workspace_id=public.workspace_scope() AND public.is_owner(workspace_id));
CREATE POLICY project_update ON projects FOR UPDATE USING (workspace_id=public.workspace_scope() AND id=public.project_scope() AND public.is_owner(workspace_id)) WITH CHECK (workspace_id=public.workspace_scope() AND id=public.project_scope() AND public.is_owner(workspace_id));

ALTER TABLE project_members ENABLE ROW LEVEL SECURITY;
ALTER TABLE project_members FORCE ROW LEVEL SECURITY;
CREATE POLICY project_member_read ON project_members FOR SELECT USING (workspace_id=public.workspace_scope() AND project_id=public.project_scope() AND public.can_project(workspace_id,project_id) AND (user_id=public.actor_id() OR public.is_owner(workspace_id)));
CREATE POLICY project_member_write ON project_members FOR ALL USING (workspace_id=public.workspace_scope() AND project_id=public.project_scope() AND public.is_owner(workspace_id)) WITH CHECK (workspace_id=public.workspace_scope() AND project_id=public.project_scope() AND public.is_owner(workspace_id));

ALTER TABLE markets ENABLE ROW LEVEL SECURITY;
ALTER TABLE markets FORCE ROW LEVEL SECURITY;
CREATE POLICY market_read ON markets FOR SELECT USING (workspace_id=public.workspace_scope() AND project_id=public.project_scope() AND public.can_project(workspace_id,project_id));
CREATE POLICY market_write ON markets FOR ALL USING (workspace_id=public.workspace_scope() AND project_id=public.project_scope() AND public.is_owner(workspace_id)) WITH CHECK (workspace_id=public.workspace_scope() AND project_id=public.project_scope() AND public.is_owner(workspace_id));

ALTER TABLE project_domains ENABLE ROW LEVEL SECURITY;
ALTER TABLE project_domains FORCE ROW LEVEL SECURITY;
CREATE POLICY domain_read ON project_domains FOR SELECT USING (workspace_id=public.workspace_scope() AND project_id=public.project_scope() AND public.can_project(workspace_id,project_id));
CREATE POLICY domain_create ON project_domains FOR INSERT WITH CHECK (workspace_id=public.workspace_scope() AND project_id=public.project_scope() AND public.is_owner(workspace_id) AND verified_at IS NULL);
CREATE POLICY domain_update ON project_domains FOR UPDATE USING (workspace_id=public.workspace_scope() AND project_id=public.project_scope() AND public.is_owner(workspace_id)) WITH CHECK (workspace_id=public.workspace_scope() AND project_id=public.project_scope() AND public.is_owner(workspace_id));
CREATE POLICY domain_delete ON project_domains FOR DELETE USING (workspace_id=public.workspace_scope() AND project_id=public.project_scope() AND public.is_owner(workspace_id));

ALTER TABLE audit_events ENABLE ROW LEVEL SECURITY;
ALTER TABLE audit_events FORCE ROW LEVEL SECURITY;
CREATE POLICY audit_read ON audit_events FOR SELECT USING (workspace_id=public.workspace_scope() AND public.is_owner(workspace_id));
CREATE POLICY audit_append ON audit_events FOR INSERT WITH CHECK (workspace_id=public.workspace_scope() AND public.is_owner(workspace_id) AND actor_id=public.actor_id() AND (project_id IS NULL OR project_id=public.project_scope()));

REVOKE ALL ON FUNCTION public.actor_id(), public.workspace_scope(), public.project_scope(), public.is_owner(uuid), public.can_workspace(uuid), public.can_project(uuid,uuid) FROM PUBLIC;
REVOKE ALL ON users, workspaces, memberships, projects, project_members, markets, project_domains, audit_events FROM PUBLIC;
-- NOLOGIN groups are installed by the local operator before this migration.
GRANT USAGE ON SCHEMA public TO seo_optimus_app, seo_optimus_backup;
GRANT EXECUTE ON FUNCTION public.actor_id(), public.workspace_scope(), public.project_scope(), public.is_owner(uuid), public.can_workspace(uuid), public.can_project(uuid,uuid) TO seo_optimus_app, seo_optimus_backup;
GRANT SELECT, INSERT ON users TO seo_optimus_app;
GRANT SELECT, INSERT, UPDATE ON workspaces, memberships, projects TO seo_optimus_app;
GRANT SELECT, INSERT, DELETE ON project_members TO seo_optimus_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON markets, project_domains TO seo_optimus_app;
GRANT SELECT, INSERT ON audit_events TO seo_optimus_app;
GRANT SELECT ON users, workspaces, memberships, projects, project_members, markets, project_domains, audit_events TO seo_optimus_backup;
ALTER TABLE users OWNER TO seo_optimus_migrate;
ALTER TABLE workspaces OWNER TO seo_optimus_migrate;
ALTER TABLE memberships OWNER TO seo_optimus_migrate;
ALTER TABLE projects OWNER TO seo_optimus_migrate;
ALTER TABLE project_members OWNER TO seo_optimus_migrate;
ALTER TABLE markets OWNER TO seo_optimus_migrate;
ALTER TABLE project_domains OWNER TO seo_optimus_migrate;
ALTER TABLE audit_events OWNER TO seo_optimus_migrate;
