CREATE TABLE gsc_grants (
    id uuid PRIMARY KEY, workspace_id uuid NOT NULL, project_id uuid NOT NULL,
    actor_id uuid NOT NULL REFERENCES users(id),
    status varchar(16) NOT NULL CHECK (status IN ('pending','active','quarantined','revoked')),
    created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY(workspace_id,project_id) REFERENCES projects(workspace_id,id),
    UNIQUE(workspace_id,project_id,id)
);
ALTER TABLE gsc_grants ENABLE ROW LEVEL SECURITY;
ALTER TABLE gsc_grants FORCE ROW LEVEL SECURITY;
CREATE POLICY gsc_grant_owner ON gsc_grants USING (
    workspace_id=public.workspace_scope() AND project_id=public.project_scope()
    AND public.can_project(workspace_id,project_id) AND public.is_owner(workspace_id)
);
CREATE POLICY gsc_grant_creator ON gsc_grants AS RESTRICTIVE FOR INSERT
    WITH CHECK (actor_id=public.actor_id() AND status='pending');
REVOKE ALL ON gsc_grants FROM PUBLIC;
GRANT SELECT,INSERT ON gsc_grants TO seo_optimus_app;
GRANT UPDATE(status,updated_at) ON gsc_grants TO seo_optimus_app;
GRANT SELECT ON gsc_grants TO seo_optimus_backup;
ALTER TABLE gsc_grants OWNER TO seo_optimus_migrate;
