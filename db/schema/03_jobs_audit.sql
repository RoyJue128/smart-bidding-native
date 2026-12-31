-- 租约和检查点用于恢复异步工作，执行批次防止迟到结果覆盖新结果。
-- 三份台账只追加，不保存原文、口令或请求载荷。
create table public.async_jobs (
    id bigint generated always as identity primary key,
    org_id bigint not null references public.organizations(id),
    project_id bigint, actor_id uuid not null, request_id uuid not null,
    job_type text not null, status text not null default 'queued'
        check(status in ('queued','running','succeeded','failed','cancelled')),
    progress_pct smallint not null default 0 check(progress_pct between 0 and 100),
    current_step text not null default '等待处理', checkpoint_json jsonb not null default '{}',
    input_revision bigint not null, revision bigint not null default 1,
    lease_until timestamptz, error_message text, updated_at timestamptz not null default now(),
    unique(org_id,id), unique(org_id,actor_id,job_type,request_id),
    check(input_revision>0 and revision>0),
    -- 允许恢复中断时尚未取得租约的 running 任务。其余状态一律没有租约。
    check(status='running' or lease_until is null),
    check(jsonb_typeof(checkpoint_json)='object'),
    foreign key (org_id, actor_id) references public.user_profiles(org_id,id),
    foreign key (org_id, project_id) references public.projects(org_id,id)
);
create index on public.async_jobs(org_id,status,lease_until);
create index on public.async_jobs(org_id,project_id);
create table public.engine_settings (
    id bigint generated always as identity primary key,
    org_id bigint not null references public.organizations(id),
    offline_enabled boolean not null, version int not null check(version>0),
    unique(org_id,id), unique(org_id,version)
);
create table public.audit_logs (
    id bigint generated always as identity primary key,
    org_id bigint not null references public.organizations(id),
    actor_id uuid not null, action text not null, target_type text not null, target_id text not null,
    request_id uuid not null, result text not null, created_at timestamptz not null default now(),
    unique(org_id,id), foreign key (org_id, actor_id) references public.user_profiles(org_id,id)
);
create index on public.audit_logs(org_id,created_at desc);
create index on public.audit_logs(org_id,actor_id);
create index on public.audit_logs(org_id,request_id);
create table public.llm_outbound_logs (
    id bigint generated always as identity primary key,
    org_id bigint not null references public.organizations(id),
    actor_id uuid not null, project_id bigint, skill_name text not null, doc_id bigint,
    segment_ref text not null, request_id uuid not null, redacted boolean not null check(redacted),
    status text not null, latency_ms int check(latency_ms>=0), created_at timestamptz not null default now(),
    unique(org_id,id), unique(org_id,request_id,status),
    foreign key (org_id, actor_id) references public.user_profiles(org_id,id),
    foreign key (org_id, project_id) references public.projects(org_id,id)
);
create index on public.llm_outbound_logs(org_id,created_at desc);
create index on public.llm_outbound_logs(org_id,actor_id);
create index on public.llm_outbound_logs(org_id,project_id);
alter table public.async_jobs enable row level security;
alter table public.engine_settings enable row level security;
alter table public.audit_logs enable row level security;
alter table public.llm_outbound_logs enable row level security;
select private.isolate('public.async_jobs');
select private.isolate('public.engine_settings',true);
select private.isolate('public.audit_logs',true);
select private.isolate('public.llm_outbound_logs',true);
-- M1 尚无实际出站通道，仓储及数据库均拒绝伪造出站事件。
revoke insert on public.llm_outbound_logs from workbench_api;
