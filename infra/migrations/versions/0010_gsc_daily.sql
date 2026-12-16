CREATE TABLE gsc_fixture_daily (
 id uuid PRIMARY KEY, workspace_id uuid NOT NULL, project_id uuid NOT NULL,
 integration_id uuid NOT NULL, job_id uuid NOT NULL,
 day date NOT NULL, search_type varchar(16) NOT NULL, grain varchar(32) NOT NULL,
 dimensions jsonb NOT NULL, dimension_key varchar(64) NOT NULL,
 clicks bigint NOT NULL, impressions bigint NOT NULL,
 position_weighted_sum numeric, is_final boolean NOT NULL,
 created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
 UNIQUE(integration_id, day, search_type, grain, dimension_key),
 CHECK(clicks >= 0 AND impressions >= 0),
 FOREIGN KEY(workspace_id,project_id,integration_id)
 REFERENCES gsc_fixture_connections(workspace_id,project_id,id) ON DELETE CASCADE,
 FOREIGN KEY(workspace_id,project_id,job_id) REFERENCES jobs(workspace_id,project_id,id)
);
ALTER TABLE gsc_fixture_daily ENABLE ROW LEVEL SECURITY;
ALTER TABLE gsc_fixture_daily FORCE ROW LEVEL SECURITY;
CREATE POLICY scoped_owner ON gsc_fixture_daily USING (
 workspace_id=public.workspace_scope() AND project_id=public.project_scope()
 AND public.can_project(workspace_id,project_id) AND public.is_owner(workspace_id)
);
REVOKE ALL ON gsc_fixture_daily FROM PUBLIC;
GRANT SELECT,INSERT,DELETE ON gsc_fixture_daily TO seo_optimus_app;
GRANT UPDATE(job_id,clicks,impressions,position_weighted_sum,is_final,updated_at)
 ON gsc_fixture_daily TO seo_optimus_app;
GRANT SELECT ON gsc_fixture_daily TO seo_optimus_backup;
ALTER TABLE gsc_fixture_daily OWNER TO seo_optimus_migrate;
