-- Scope helpers stay read-only; control login cannot read tenant tables directly.
CREATE FUNCTION public.can_edit_project(w uuid, p uuid) RETURNS boolean LANGUAGE sql STABLE
SECURITY DEFINER SET search_path = pg_catalog, public AS $$
 SELECT public.can_project(w,p) AND EXISTS (SELECT 1 FROM public.memberships
 WHERE workspace_id=w AND user_id=public.actor_id() AND status='active' AND role IN ('owner','editor'))
$$;
REVOKE ALL ON FUNCTION public.can_edit_project(uuid,uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.can_edit_project(uuid,uuid) TO seo_optimus_app;

-- Only control can discover bounded opaque pointers. No payloads/credentials/results.
CREATE FUNCTION public.job_pointers() RETURNS TABLE(kind text, id uuid, actor uuid, project uuid)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public AS $$
 SELECT q.kind,q.id,q.actor,q.project FROM (
 SELECT 'job'::text kind,j.id,j.requested_by actor,j.project_id project,j.updated_at due
 FROM public.jobs j WHERE j.status IN ('queued','running','retry_wait')
 UNION ALL
 SELECT 'outbox',o.id,j.requested_by,j.project_id,o.created_at
 FROM public.outbox o JOIN public.jobs j ON j.id=o.job_id WHERE o.published_at IS NULL
 UNION ALL
 SELECT 'schedule',s.id,s.requested_by,s.project_id,s.next_run_at
 FROM public.schedules s WHERE s.enabled AND s.next_run_at<=clock_timestamp()
 ) q ORDER BY q.due,q.id LIMIT 200
$$;
CREATE FUNCTION public.job_pointer(j uuid) RETURNS TABLE(actor uuid, project uuid)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public AS $$
 SELECT requested_by,project_id FROM public.jobs WHERE id=j
$$;

-- Permission revocation must not leave a job permanently running. This function
-- can only fail unauthorized nonterminal work / disable unauthorized schedules.
CREATE FUNCTION public.job_deny(k text, resource uuid) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
DECLARE j public.jobs; s public.schedules;
BEGIN
 IF k='schedule' THEN
  SELECT * INTO s FROM public.schedules WHERE id=resource FOR UPDATE;
  IF NOT FOUND THEN RETURN; END IF;
  PERFORM set_config('app.actor_id',s.requested_by::text,true);
  IF NOT public.can_edit_project(s.workspace_id,s.project_id) THEN
   UPDATE public.schedules SET enabled=false,updated_at=clock_timestamp() WHERE id=resource;
  END IF;
 ELSE
  SELECT jobs.* INTO j FROM public.jobs WHERE jobs.id=(CASE WHEN k='outbox' THEN
    (SELECT job_id FROM public.outbox WHERE id=resource) ELSE resource END) FOR UPDATE;
  IF NOT FOUND THEN RETURN; END IF;
  PERFORM set_config('app.actor_id',j.requested_by::text,true);
  IF NOT public.can_edit_project(j.workspace_id,j.project_id) AND j.status IN ('queued','running','retry_wait') THEN
   UPDATE public.jobs SET status='failed',error_code='JOB_PERMISSION_REVOKED',
    finished_at=clock_timestamp(),updated_at=clock_timestamp(),event_seq=event_seq+1 WHERE id=j.id;
   UPDATE public.job_steps SET status='failed',error_code='JOB_PERMISSION_REVOKED',lease_token=NULL,
    lease_until=NULL,updated_at=clock_timestamp() WHERE job_id=j.id;
   INSERT INTO public.job_events(id,workspace_id,project_id,job_id,seq,event_type,payload)
    VALUES(gen_random_uuid(),j.workspace_id,j.project_id,j.id,j.event_seq+1,'job.finished',
    jsonb_build_object('job_id',j.id,'status','failed','error_code','JOB_PERMISSION_REVOKED'));
  END IF;
  IF NOT public.can_edit_project(j.workspace_id,j.project_id) THEN
   UPDATE public.outbox SET published_at=clock_timestamp() WHERE job_id=j.id AND published_at IS NULL;
  END IF;
 END IF;
END $$;
REVOKE ALL ON FUNCTION public.job_pointers(), public.job_pointer(uuid), public.job_deny(text,uuid) FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO seo_optimus_control;
GRANT EXECUTE ON FUNCTION public.job_pointers(), public.job_pointer(uuid), public.job_deny(text,uuid) TO seo_optimus_control;

DO $$ DECLARE t text; BEGIN
 FOREACH t IN ARRAY ARRAY['jobs','job_steps','job_events','outbox','schedules'] LOOP
  EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY',t);
  EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY',t);
  EXECUTE format('CREATE POLICY scoped_read ON %I FOR SELECT USING (workspace_id=public.workspace_scope() AND project_id=public.project_scope() AND public.can_project(workspace_id,project_id))',t);
  EXECUTE format('CREATE POLICY scoped_insert ON %I FOR INSERT WITH CHECK (workspace_id=public.workspace_scope() AND project_id=public.project_scope() AND public.can_edit_project(workspace_id,project_id))',t);
  IF t<>'job_events' THEN
   EXECUTE format('CREATE POLICY scoped_update ON %I FOR UPDATE USING (workspace_id=public.workspace_scope() AND project_id=public.project_scope() AND public.can_edit_project(workspace_id,project_id)) WITH CHECK (workspace_id=public.workspace_scope() AND project_id=public.project_scope() AND public.can_edit_project(workspace_id,project_id))',t);
   EXECUTE format('GRANT UPDATE ON %I TO seo_optimus_app',t);
  END IF;
  EXECUTE format('REVOKE ALL ON %I FROM PUBLIC',t);
  EXECUTE format('GRANT SELECT,INSERT ON %I TO seo_optimus_app',t);
  EXECUTE format('GRANT SELECT ON %I TO seo_optimus_backup',t);
  EXECUTE format('ALTER TABLE %I OWNER TO seo_optimus_migrate',t);
 END LOOP;
END $$;
