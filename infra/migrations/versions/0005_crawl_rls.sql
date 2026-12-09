-- Tenant tables: same scoped authorization as durable jobs. Artifacts expose no
-- application DELETE; retention/deletion is a separately authorized operator flow.
DO $$ DECLARE t text; BEGIN
 FOREACH t IN ARRAY ARRAY['crawl_runs','crawl_frontier','crawl_artifacts','pages','page_snapshots','link_edges'] LOOP
  EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY',t);
  EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY',t);
  EXECUTE format('CREATE POLICY scoped_read ON %I FOR SELECT USING (workspace_id=public.workspace_scope() AND project_id=public.project_scope() AND public.can_project(workspace_id,project_id))',t);
  EXECUTE format('CREATE POLICY scoped_insert ON %I FOR INSERT WITH CHECK (workspace_id=public.workspace_scope() AND project_id=public.project_scope() AND public.can_edit_project(workspace_id,project_id))',t);
  EXECUTE format('REVOKE ALL ON %I FROM PUBLIC',t);
  EXECUTE format('GRANT SELECT,INSERT ON %I TO seo_optimus_app',t);
  IF t NOT IN ('page_snapshots','link_edges') THEN
   EXECUTE format('CREATE POLICY scoped_update ON %I FOR UPDATE USING (workspace_id=public.workspace_scope() AND project_id=public.project_scope() AND public.can_edit_project(workspace_id,project_id)) WITH CHECK (workspace_id=public.workspace_scope() AND project_id=public.project_scope() AND public.can_edit_project(workspace_id,project_id))',t);
   EXECUTE format('GRANT UPDATE ON %I TO seo_optimus_app',t);
  END IF;
  EXECUTE format('GRANT SELECT ON %I TO seo_optimus_backup',t);
  EXECUTE format('ALTER TABLE %I OWNER TO seo_optimus_migrate',t);
 END LOOP;
END $$;

-- Public host rate coordination across projects; no tenant IDs or content here.
-- App/control/backup cannot read it. Functions accept only a scoped frontier and
-- its active job lease, derive hostname from saved normalized URL, and return
-- only a wait timestamp. PostgreSQL operator owns these narrow local functions.
ALTER TABLE crawl_host_slots ENABLE ROW LEVEL SECURITY;
ALTER TABLE crawl_host_slots FORCE ROW LEVEL SECURITY;
REVOKE ALL ON crawl_host_slots FROM PUBLIC,seo_optimus_app,seo_optimus_control,seo_optimus_backup;
ALTER TABLE crawl_host_slots OWNER TO seo_optimus_migrate;

CREATE FUNCTION public.crawl_host_slot(f uuid, lease uuid, delay_seconds double precision, release_slot boolean)
RETURNS timestamptz LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public AS $$
DECLARE h text; slot public.crawl_host_slots; ts timestamptz:=clock_timestamp();
BEGIN
 IF delay_seconds IS NULL OR delay_seconds<1 OR delay_seconds>3600 OR delay_seconds='NaN'::float8 THEN
  RAISE EXCEPTION 'CRAWL_RATE_INVALID' USING ERRCODE='42501';
 END IF;
 SELECT split_part(split_part(cf.fetch_url,'://',2),'/',1) INTO h
 FROM public.crawl_frontier cf JOIN public.crawl_runs cr ON cr.id=cf.run_id
 JOIN public.jobs j ON j.id=cr.job_id JOIN public.job_steps s ON s.job_id=j.id
 WHERE cf.id=f AND cf.workspace_id=public.workspace_scope() AND cf.project_id=public.project_scope()
 AND public.can_edit_project(cf.workspace_id,cf.project_id) AND j.requested_by=public.actor_id()
 AND j.status='running' AND s.lease_token=lease AND s.lease_until>ts;
 IF h IS NULL OR length(h)>253 THEN RAISE EXCEPTION 'CRAWL_SCOPE_INVALID' USING ERRCODE='42501'; END IF;
 IF release_slot THEN
  UPDATE public.crawl_host_slots SET lease_until=ts,next_at=greatest(next_at,ts+make_interval(secs=>delay_seconds))
   WHERE hostname=h AND token=lease;
  RETURN NULL;
 END IF;
 INSERT INTO public.crawl_host_slots(hostname,next_at,lease_until,token) VALUES(h,ts,ts,lease) ON CONFLICT DO NOTHING;
 SELECT * INTO slot FROM public.crawl_host_slots WHERE hostname=h FOR UPDATE;
 IF greatest(slot.next_at,slot.lease_until)>ts THEN RETURN greatest(slot.next_at,slot.lease_until); END IF;
 UPDATE public.crawl_host_slots SET next_at=ts+make_interval(secs=>delay_seconds),lease_until=ts+interval '15 seconds',token=lease WHERE hostname=h;
 RETURN NULL;
END $$;
REVOKE ALL ON FUNCTION public.crawl_host_slot(uuid,uuid,double precision,boolean) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.crawl_host_slot(uuid,uuid,double precision,boolean) TO seo_optimus_app;
