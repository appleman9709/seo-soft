CREATE TABLE gsc_fixture_connections (
        id uuid PRIMARY KEY, workspace_id uuid NOT NULL, project_id uuid NOT NULL UNIQUE,
        actor_id uuid NOT NULL REFERENCES users(id),
        state_hash varchar(64), code_hash varchar(64), challenge varchar(43),
        expires_at timestamptz, property_id varchar(256), version integer NOT NULL DEFAULT 1,
        created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
        UNIQUE(workspace_id,project_id,id),
        FOREIGN KEY(workspace_id,project_id) REFERENCES projects(workspace_id,id),
        CHECK ((state_hash IS NULL AND code_hash IS NULL AND challenge IS NULL AND expires_at IS NULL)
            OR (state_hash IS NOT NULL AND code_hash IS NOT NULL AND challenge IS NOT NULL
                AND expires_at IS NOT NULL AND property_id IS NULL))
    );
    ALTER TABLE gsc_fixture_connections ENABLE ROW LEVEL SECURITY;
    ALTER TABLE gsc_fixture_connections FORCE ROW LEVEL SECURITY;
    CREATE POLICY fixture_owner ON gsc_fixture_connections USING (
        workspace_id=public.workspace_scope() AND project_id=public.project_scope()
        AND public.can_project(workspace_id,project_id) AND public.is_owner(workspace_id)
        AND actor_id=public.actor_id()
    );
    REVOKE ALL ON gsc_fixture_connections FROM PUBLIC;
    GRANT SELECT,INSERT,DELETE ON gsc_fixture_connections TO seo_optimus_app;
    GRANT UPDATE(state_hash,code_hash,challenge,expires_at,property_id,version,updated_at)
        ON gsc_fixture_connections TO seo_optimus_app;
    GRANT SELECT ON gsc_fixture_connections TO seo_optimus_backup;
    ALTER TABLE gsc_fixture_connections OWNER TO seo_optimus_migrate;
