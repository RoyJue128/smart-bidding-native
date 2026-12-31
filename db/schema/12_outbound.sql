-- 只扩展原有台账。每次发送保留一条发起、至多一条终态；无文件不补造来源。
-- 旧行没有输入版，不推测原业务参数。业务角色不能直接写表或充当记账角色。
alter table public.engine_settings add column selected_model text
    check(selected_model in ('deepseek-flash','deepseek-v4-pro'));
alter table public.llm_outbound_logs
    add column model_name text check(model_name in ('deepseek-flash','deepseek-v4-pro')),
    add column engine_version int,
    add column started_tx xid8,
    add foreign key(org_id,engine_version) references public.engine_settings(org_id,version),
    add column input_revision bigint check(input_revision>0),
    add column stage_no smallint check(stage_no between 1 and 6),
    add column doc_revision bigint check(doc_revision>0),
    add constraint outbound_versions check(input_revision is null or (
        model_name is not null and engine_version is not null and started_tx is not null
        and project_id is not null and stage_no is not null and (doc_id is null)=(doc_revision is null)
        and ((status='started' and latency_ms is null) or
             (status in ('succeeded','failed','timeout','rejected') and latency_ms is not null))));

create unique index outbound_one_result on public.llm_outbound_logs(org_id,request_id)
    where input_revision is not null and status<>'started';
create index outbound_started on public.llm_outbound_logs(org_id,request_id) where status='started';
create index outbound_recent on public.llm_outbound_logs(org_id,created_at desc,id desc);

-- 不给普通会话或 API 角色新增表写权限。函数所有者无登录及绕过 RLS 的能力。
create role workbench_ledger nologin nobypassrls;
grant authenticated to workbench_ledger;
grant insert on public.llm_outbound_logs to workbench_ledger;
create policy ledger_only on public.llm_outbound_logs for insert to workbench_ledger
    with check(org_id=(select private.member_org()) and actor_id=(select auth.uid())
        and input_revision is not null and redacted);

-- 仅在下方受限函数中调用。只有待拆解及补遗读取实际匹配的招标原件。
create function private.outbound_job(j public.async_jobs, skill text, stage int) returns boolean
language sql stable set search_path='' as $$
    select exists (
        select from (values
            ('tender-clause-extract',1,'tender_package'),
            ('tender-clause-extract',1,'tender_addendum'),
            ('gap-remediation-advisor',2,'match_recalculate'),
            ('deviation-table-draft',2,'match_recalculate'),
            ('outline-planner',3,'outline_plan'),
            ('section-draft-writer',4,'chapter_draft'),
            ('consistency-and-placeholder-scan',4,'chapter_draft'),
            ('consistency-and-placeholder-scan',6,'review_scan'),
            ('supervisor-review-brief',6,'review_scan')
        ) allowed(purpose,number,kind)
        where (allowed.purpose,allowed.number,allowed.kind)=(skill,stage,j.job_type))
$$;
revoke all on function private.outbound_job(public.async_jobs,text,int) from public;
grant execute on function private.outbound_job(public.async_jobs,text,int) to workbench_api;

-- 以业务角色取锁，沿用租约和有效输入约束。零表示无文件，正数为核实过的原件版本。
create function private.outbound_scope(
    project bigint, skill text, version_no bigint, stage int, task bigint, claim bigint, doc bigint,
    out verdict text, out file_version bigint
) language plpgsql security definer set search_path='' as $$
declare
    tenant bigint := private.member_org();
    current_version bigint;
    job public.async_jobs%rowtype;
begin
    verdict := 'FORBIDDEN';
    select revision into current_version from public.projects where org_id=tenant and id=project
        and status in ('drafting','review') and not is_historical_archive for share;
    if not found then return; end if;
    if current_version<>version_no then verdict:='STALE_VERSION'; return; end if;
    -- 待拆解时阶段一尚未解锁，只有已领取的拆解任务能在此时出站。
    if (select count(*) from public.project_stage_states s
        where s.org_id=tenant and s.project_id=project and s.input_revision=version_no
          and (s.stage_no>=stage or s.state='confirmed')
          and (s.stage_no<>stage or s.state<>'locked' or skill='tender-clause-extract'))<>6
        then verdict:='STAGE_CONFLICT'; return; end if;
    file_version := 0;
    if skill='assistant-message' then
        if task=0 and claim=0 and doc=0 then verdict:='ok'; end if;
        return;
    end if;
    select * into job from public.async_jobs j where j.org_id=tenant
        and j.project_id=project and j.actor_id=auth.uid() and j.id=task for share;
    if not found or not private.outbound_job(job,skill,stage) then return; end if;
    if skill='tender-clause-extract' then
        select d.revision into file_version from private.tender_inputs i
        join public.tender_documents d on (d.org_id,d.project_id,d.id)=(i.org_id,i.project_id,i.doc_id)
        join public.file_objects f on (f.org_id,f.project_id,f.id,f.revision)=
            (d.org_id,d.project_id,d.file_id,d.revision)
        where (i.org_id,i.project_id,i.job_id,i.doc_id,i.revision)=
            (tenant,project,task,doc,version_no) and f.active for share of f;
        if not found then return; end if;
    elsif doc<>0 then return;
    end if;
    verdict := 'JOB_CONFLICT';
    if job.status='running' and job.revision=claim and job.input_revision=version_no
        and private.input_current(job) and private.tender_current(job)
        and private.match_current(job) and private.authoring_current(job)
        and private.review_current(job) and job.lease_until>clock_timestamp()
        then verdict:='ok'; end if;
end;
$$;

-- 必须匹配另一已提交事务的本人发起行。离线、换版或改型号后，已发事实仍按旧值结记。
create function private.finish_outbound(
    request uuid, project bigint, skill text, location text, outcome text, model text
) returns text language plpgsql strict set search_path='' as $$
declare
    tenant bigint := private.member_org();
    previous public.llm_outbound_logs%rowtype;
    instant timestamptz;
begin
    select * into previous from public.llm_outbound_logs a
        where a.org_id=tenant and a.actor_id=auth.uid() and a.request_id=request
          and a.project_id=project and a.skill_name=skill and a.segment_ref=location
          and a.status='started' and a.model_name=model and a.input_revision is not null;
    if not found then return 'FORBIDDEN'; end if;
    if previous.started_tx=pg_current_xact_id() or exists (
        select from public.llm_outbound_logs where org_id=tenant
            and request_id=request and status<>'started') then return 'REQUEST_CONFLICT'; end if;
    instant := clock_timestamp();
    insert into public.llm_outbound_logs(org_id,actor_id,request_id,project_id,skill_name,
        doc_id,doc_revision,input_revision,stage_no,segment_ref,redacted,status,created_at,
        model_name,engine_version,started_tx,latency_ms)
    values(tenant,previous.actor_id,request,project,skill,previous.doc_id,previous.doc_revision,
        previous.input_revision,previous.stage_no,location,true,outcome,instant,
        previous.model_name,previous.engine_version,previous.started_tx,
        least(2147483647,greatest(0,floor(extract(epoch from instant-previous.created_at)*1000))));
    return 'ok';
end;
$$;
revoke all on function private.finish_outbound(uuid,bigint,text,text,text,text) from public;
grant execute on function private.finish_outbound(uuid,bigint,text,text,text,text) to workbench_ledger;

-- 不接受自由文本片段。切换与发起在同一组织串行；旧调用没有终态时拒绝另开一路。
create function private.append_outbound(
    request uuid, project bigint, skill text, version_no bigint, stage int, task bigint,
    claim bigint, doc bigint, part bigint, batch bigint, outcome text, model text
) returns text language plpgsql strict security definer set search_path='' as $$
declare
    tenant bigint := private.member_org();
    location text;
    source_version bigint;
    decision text;
    mode public.engine_settings%rowtype;
begin
    if tenant is null or project<1 or version_no<1 or stage not between 1 and 6 or task<0
       or claim<0 or doc<0 or part<1 or batch<1 or model not in ('deepseek-flash','deepseek-v4-pro')
       or outcome not in ('started','succeeded','failed','timeout','rejected')
       then return 'FORBIDDEN'; end if;
    location := format('v%s:s%s:j%s:l%s:d%s:p%s:b%s',version_no,stage,task,claim,doc,part,batch);
    perform pg_advisory_xact_lock(tenant);
    if private.member_org() is distinct from tenant then return 'FORBIDDEN'; end if;
    if outcome<>'started' then
        return private.finish_outbound(request,project,skill,location,outcome,model);
    end if;
    select * into mode from public.engine_settings where org_id=tenant order by version desc limit 1;
    if not found or mode.offline_enabled then return 'SERVICE_UNAVAILABLE'; end if;
    if mode.selected_model<>model then return 'STALE_VERSION'; end if;
    if exists(select from public.llm_outbound_logs
        where org_id=tenant and request_id=request) then return 'REQUEST_CONFLICT'; end if;
    if exists (
        select from public.llm_outbound_logs a where a.org_id=tenant and a.status='started'
        and not exists (
            select from public.llm_outbound_logs z where z.org_id=tenant
            and z.request_id=a.request_id and z.actor_id=a.actor_id
            and z.status in ('succeeded','failed','timeout','rejected'))
    ) then return 'RATE_LIMITED'; end if;
    select verdict,file_version into decision,source_version from
        private.outbound_scope(project,skill,version_no,stage,task,claim,doc);
    if decision is distinct from 'ok' then return decision; end if;
    insert into public.llm_outbound_logs(org_id,actor_id,request_id,project_id,skill_name,
        doc_id,doc_revision,input_revision,stage_no,segment_ref,redacted,status,created_at,
        model_name,engine_version,started_tx)
    values(tenant,auth.uid(),request,project,skill,nullif(doc,0),nullif(source_version,0),
        version_no,stage,location,true,outcome,clock_timestamp(),model,mode.version,pg_current_xact_id());
    return 'ok';
end;
$$;

-- 两个函数分别只有业务校验权限和受限追加权限；不以管理员权限读写或绕过行策略。
revoke all on function private.outbound_scope(bigint,text,bigint,int,bigint,bigint,bigint)
    from public,anon,authenticated;
revoke all on function private.append_outbound(uuid,bigint,text,bigint,int,bigint,bigint,bigint,bigint,bigint,text,text)
    from public,anon,authenticated;
grant execute on function private.outbound_scope(bigint,text,bigint,int,bigint,bigint,bigint)
    to workbench_ledger;
grant execute on function private.append_outbound(uuid,bigint,text,bigint,int,bigint,bigint,bigint,bigint,bigint,text,text)
    to workbench_api;
alter function private.outbound_scope(bigint,text,bigint,int,bigint,bigint,bigint) owner to workbench_api;
alter function private.append_outbound(uuid,bigint,text,bigint,int,bigint,bigint,bigint,bigint,bigint,text,text)
    owner to workbench_ledger;
