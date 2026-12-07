-- Aggregate workspace totals are visible only to its owner. Project data remains
-- RLS scoped. Editors receive only a budget gate and threshold, never amounts
-- or identifiers from other projects, including deleted projects' spending.
CREATE FUNCTION public.usage_workspace_totals(w uuid, m date)
RETURNS TABLE(held numeric, unknown_held numeric, actual numeric)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,public AS $$
 SELECT coalesce(sum(reserved_usd) FILTER(WHERE status IN ('reserved','unknown')),0),
 coalesce(sum(reserved_usd) FILTER(WHERE status='unknown'),0),
 coalesce(sum(actual_usd) FILTER(WHERE month_utc=m),0)
 FROM public.usage_reservations
 WHERE workspace_id=w AND w=public.workspace_scope() AND public.is_owner(w)
$$;
CREATE FUNCTION public.usage_workspace_check(w uuid, m date, a numeric)
RETURNS TABLE(allowed boolean, threshold integer)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,public AS $$
 SELECT x.cap>0 AND NOT x.stopped AND x.exposure+a<=x.cap,
 CASE WHEN x.exposure+a>=x.cap THEN 100 WHEN (x.exposure+a)*100>=x.cap*80 THEN 80 ELSE 0 END
 FROM (SELECT ws.monthly_budget_usd cap,ws.operations_stopped stopped,
 coalesce((SELECT sum(CASE WHEN r.status IN ('reserved','unknown') THEN r.reserved_usd ELSE 0 END
 +CASE WHEN r.month_utc=m THEN coalesce(r.actual_usd,0) ELSE 0 END)
 FROM public.usage_reservations r WHERE r.workspace_id=w),0) exposure
 FROM public.workspaces ws WHERE ws.id=w AND w=public.workspace_scope()
 AND a>=0 AND m=date_trunc('month',clock_timestamp() AT TIME ZONE 'UTC')::date
 AND public.can_edit_project(w,public.project_scope())) x
$$;
REVOKE ALL ON FUNCTION public.usage_workspace_totals(uuid,date),public.usage_workspace_check(uuid,date,numeric) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.usage_workspace_totals(uuid,date),public.usage_workspace_check(uuid,date,numeric) TO seo_optimus_app;

DO $$ DECLARE t text; BEGIN
 FOREACH t IN ARRAY ARRAY['usage_quotes','usage_reservations','usage_ledger','provider_calls','provider_fixture_receipts','usage_notices'] LOOP
  EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY',t);
  EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY',t);
  EXECUTE format('CREATE POLICY scoped_read ON %I FOR SELECT USING (workspace_id=public.workspace_scope() AND project_id=public.project_scope() AND public.can_project(workspace_id,project_id))',t);
  EXECUTE format('CREATE POLICY scoped_insert ON %I FOR INSERT WITH CHECK (workspace_id=public.workspace_scope() AND project_id=public.project_scope() AND public.can_edit_project(workspace_id,project_id))',t);
  IF t<>'usage_notices' THEN
   EXECUTE format('CREATE POLICY scoped_update ON %I FOR UPDATE USING (workspace_id=public.workspace_scope() AND project_id=public.project_scope() AND public.can_edit_project(workspace_id,project_id)) WITH CHECK (workspace_id=public.workspace_scope() AND project_id=public.project_scope() AND public.can_edit_project(workspace_id,project_id))',t);
   EXECUTE format('GRANT UPDATE ON %I TO seo_optimus_app',t);
  END IF;
  EXECUTE format('REVOKE ALL ON %I FROM PUBLIC',t);
  EXECUTE format('GRANT SELECT,INSERT ON %I TO seo_optimus_app',t);
  EXECUTE format('GRANT SELECT ON %I TO seo_optimus_backup',t);
  EXECUTE format('ALTER TABLE %I OWNER TO seo_optimus_migrate',t);
 END LOOP;
END $$;

-- Revocation closes work but must never release an uncertain external charge.
CREATE OR REPLACE FUNCTION public.job_deny(k text, resource uuid) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,public AS $$
DECLARE j public.jobs; s public.schedules; w uuid; uncertain boolean;
BEGIN
 IF k='schedule' THEN
  SELECT * INTO s FROM public.schedules WHERE id=resource FOR UPDATE;
  IF NOT FOUND THEN RETURN; END IF;
  PERFORM set_config('app.actor_id',s.requested_by::text,true);
  IF NOT public.can_edit_project(s.workspace_id,s.project_id) THEN
   UPDATE public.schedules SET enabled=false,updated_at=clock_timestamp() WHERE id=resource;
  END IF;
 ELSE
  SELECT workspace_id INTO w FROM public.jobs WHERE id=(CASE WHEN k='outbox' THEN
   (SELECT job_id FROM public.outbox WHERE id=resource) ELSE resource END);
  IF w IS NULL THEN RETURN; END IF;
  PERFORM pg_advisory_xact_lock(hashtextextended('budget:'||w::text,0));
  SELECT jobs.* INTO j FROM public.jobs WHERE jobs.id=(CASE WHEN k='outbox' THEN
   (SELECT job_id FROM public.outbox WHERE id=resource) ELSE resource END) FOR UPDATE;
  IF NOT FOUND THEN RETURN; END IF;
  PERFORM set_config('app.actor_id',j.requested_by::text,true);
  IF NOT public.can_edit_project(j.workspace_id,j.project_id) AND j.status IN ('queued','running','retry_wait') THEN
   SELECT EXISTS(SELECT 1 FROM public.provider_calls WHERE job_id=j.id AND status IN ('prepared','unknown')) INTO uncertain;
   UPDATE public.usage_reservations SET status=CASE WHEN uncertain THEN 'unknown' ELSE 'released' END,
    actual_usd=CASE WHEN uncertain THEN NULL ELSE 0 END,updated_at=clock_timestamp()
    WHERE job_id=j.id AND status IN ('reserved','unknown');
   UPDATE public.usage_ledger SET state=CASE WHEN uncertain THEN 'unknown' ELSE 'released' END,
    actual_usd=CASE WHEN uncertain THEN NULL ELSE 0 END,updated_at=clock_timestamp()
    WHERE job_id=j.id AND state IN ('reserved','unknown');
   UPDATE public.jobs SET status='failed',error_code='JOB_PERMISSION_REVOKED',provider_outcome_unknown=uncertain,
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
