-- 所有业务关联均同时带组织与对象主键。各阶段确认同项目一起加锁。
-- 归档不删除项目或用户，未完成拆解时不解锁阶段。
create table public.projects (
    id bigint generated always as identity primary key,
    org_id bigint not null references public.organizations(id),
    owner_user_id uuid not null,
    title text not null check(length(trim(title)) between 1 and 120),
    tender_code text, selected_package_name text, max_bid_limit_wan numeric(14,2),
    bid_deadline timestamptz,
    current_stage smallint not null default 1 check(current_stage between 1 and 6),
    status text not null default 'drafting' check(status in ('drafting','review','archived','abandoned')),
    revision bigint not null default 1 check(revision>0),
    is_historical_archive boolean not null default false,
    created_at timestamptz not null default now(),
    unique(org_id,id),
    foreign key (org_id, owner_user_id) references public.user_profiles(org_id,id)
);
create index on public.projects(org_id,status,bid_deadline);
create index on public.projects(org_id,owner_user_id);
create table public.project_stage_states (
    id bigint generated always as identity primary key,
    org_id bigint not null references public.organizations(id),
    project_id bigint not null,
    stage_no smallint not null check(stage_no between 1 and 6),
    state text not null default 'locked'
        check(state in ('locked','not_started','in_progress','confirmed','needs_review')),
    confirmed_by uuid, confirmed_at timestamptz, input_revision bigint not null default 1,
    unique(org_id,id), unique(org_id,project_id,stage_no),
    foreign key (org_id, project_id) references public.projects(org_id,id),
    foreign key (org_id, confirmed_by) references public.user_profiles(org_id,id),
    check((confirmed_by is null) = (confirmed_at is null)),
    check((state='confirmed') = (confirmed_by is not null)),
    check(input_revision>0)
);
create index on public.project_stage_states(org_id,confirmed_by);
alter table public.projects enable row level security;
alter table public.project_stage_states enable row level security;
select private.isolate('public.projects');
select private.isolate('public.project_stage_states');

-- 只存幂等指纹和返回的非敏感代号，不持久化请求体。
create table private.operations (
    org_id bigint not null references public.organizations(id),
    actor_id uuid not null, request_id uuid not null, fingerprint text not null,
    receipt jsonb not null, created_at timestamptz not null default now(),
    primary key(org_id,actor_id,request_id),
    foreign key (org_id, actor_id) references public.user_profiles(org_id,id)
);
alter table private.operations enable row level security;
revoke all on private.operations from public,anon,authenticated;
grant select,insert on private.operations to workbench_api;
create policy own_receipts on private.operations to workbench_api
    using (org_id=(select private.member_org()) and actor_id=(select auth.uid()))
    with check (org_id=(select private.member_org()) and actor_id=(select auth.uid()));
