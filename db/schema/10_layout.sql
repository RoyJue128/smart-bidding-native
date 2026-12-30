-- 每次重排新建项目版。确认版继续引用原渲染任务与原私桶版本，不复制、不更新旧对象。
-- 证明只保存结构位置、摘要和检查结论，正文仍归书稿，字节仅存私桶。
create table public.layout_configs (
    id bigint generated always as identity primary key,
    org_id bigint not null references public.organizations(id),
    project_id bigint not null, input_revision bigint not null check(input_revision>0),
    snapshot_id bigint not null, job_id bigint not null, render_revision bigint not null,
    actor_id uuid not null, page_settings jsonb not null, details jsonb not null,
    status text not null check(status in ('processing','rendering','ready','blocked','confirmed')),
    last_diff_chars int check(last_diff_chars>=0), last_diff_verified_at timestamptz,
    created_at timestamptz not null default statement_timestamp(),
    unique(org_id,project_id,input_revision),
    foreign key(org_id,project_id) references public.projects(org_id,id),
    foreign key(org_id,project_id,snapshot_id)
        references private.section_snapshots(org_id,project_id,id),
    foreign key(org_id,project_id,job_id,render_revision)
        references public.async_jobs(org_id,project_id,id,input_revision),
    foreign key(org_id,actor_id) references public.user_profiles(org_id,id),
    check(input_revision=render_revision+case when status='confirmed' then 1 else 0 end),
    check(jsonb_typeof(details)='object' and jsonb_typeof(page_settings)='object'),
    check(details->>'status'=status and details->'config'=page_settings),
    check((status in ('ready','blocked','confirmed'))=(last_diff_verified_at is not null)),
    check((last_diff_verified_at is null)=(last_diff_chars is null)),
    check(status not in ('ready','confirmed') or last_diff_chars=0)
);
create index on public.layout_configs(org_id,project_id,snapshot_id);
create index on public.layout_configs(org_id,actor_id);
create index on public.layout_configs(org_id,job_id);
alter table public.layout_configs enable row level security;
select private.isolate('public.layout_configs',true);
grant update(status,details,last_diff_chars,last_diff_verified_at)
    on public.layout_configs to workbench_api;

create table private.layout_artifacts (
    org_id bigint not null, project_id bigint not null, job_id bigint not null,
    render_revision bigint not null, file_id bigint not null, object_key text not null,
    format text not null check(format in ('docx','pdf')),
    sha256 text not null check(sha256 ~ '^[0-9a-f]{64}$'),
    byte_count int not null check(byte_count between 1 and 52428800),
    primary key(org_id,job_id,format), unique(org_id,file_id),
    foreign key(org_id,project_id,job_id,render_revision)
        references public.async_jobs(org_id,project_id,id,input_revision),
    foreign key(org_id,project_id,file_id,object_key,render_revision)
        references public.file_objects(org_id,project_id,id,object_key,revision)
);
create index on private.layout_artifacts(org_id,project_id,job_id);
alter table private.layout_artifacts enable row level security;
select private.isolate('private.layout_artifacts',true);
revoke select on public.layout_configs,private.layout_artifacts from authenticated;
grant select on public.layout_configs,private.layout_artifacts to workbench_api;

-- 排版使用阶段四原样延续的快照。即使规则和修订未动，原件过期、撤销或清洗块
-- 下架也会失效。包括下一次轮询、续租和最终发布，均按数据库当前可用输入核实。
create view private.layout_inputs with (security_invoker=true) as
select s.org_id,s.project_id,s.revision,s.id as snapshot_id,s.package_ref
from private.section_snapshots s join private.section_projects p
  on (s.org_id,s.project_id,s.revision,s.package_ref,s.match_snapshot_id,s.rule_version)=
     (p.org_id,p.project_id,p.revision,p.package_ref,p.match_snapshot_id,p.rule_version)
where s.states[1:4]=array['confirmed','confirmed','confirmed','confirmed']
  and s.states[6]<>'confirmed' and s.states[5]<>'locked'
  and s.states=array(select a.state from public.project_stage_states a
      where a.org_id=s.org_id and a.project_id=s.project_id and a.input_revision=s.revision
      order by a.stage_no)
  and not exists (
    select from private.section_bindings b
    where (b.org_id,b.project_id,b.snapshot_id)=(s.org_id,s.project_id,s.id)
      and ((b.asset_id is not null and not exists (
        select from private.match_candidates v
        where (v.org_id,v.project_id,v.revision,v.kind,v.id,v.version)=
              (s.org_id,s.project_id,s.revision,'asset',b.asset_id,b.source_version)))
      or (b.history_id is not null and not exists (
        select from private.section_history h
        where (h.org_id,h.id,h.version,h.page_no)=
              (s.org_id,b.history_id,b.source_version,b.page_no)
          and (b.chunk_index is null or h.chunk_index=b.chunk_index)))));
revoke all on private.layout_inputs from public,anon,authenticated;
grant select on private.layout_inputs to workbench_api;

create view private.current_layouts with (security_invoker=true) as
select c.org_id,c.project_id,c.input_revision,c.id,c.job_id,c.actor_id,c.status
from public.layout_configs c join private.layout_inputs i
  on (i.org_id,i.project_id,i.revision,i.snapshot_id)=
     (c.org_id,c.project_id,c.input_revision,c.snapshot_id)
where not exists (
    select from (values ('docx'),('pdf')) as kind(name)
    where c.details->kind.name<>'null'::jsonb and not exists (
        select from private.layout_artifacts a join public.file_objects f
          on (a.org_id,a.project_id,a.file_id,a.render_revision)=
             (f.org_id,f.project_id,f.id,f.revision)
        where (a.org_id,a.project_id,a.job_id,a.format)=(c.org_id,c.project_id,c.job_id,kind.name)
          and f.active and a.object_key=c.details->kind.name->>'key'
          and a.sha256=c.details->kind.name->>'digest'
          and a.byte_count=(c.details->kind.name->>'size')::int));
revoke all on private.current_layouts from public,anon,authenticated;
grant select on private.current_layouts to workbench_api;

create function private.layout_current(j public.async_jobs) returns boolean
language sql stable set search_path='' as $$
    select j.job_type<>'layout_render' or (private.active_colleague(j.actor_id) and exists (
        select from private.current_layouts c
        where (c.org_id,c.project_id,c.job_id,c.input_revision,c.actor_id)=
              (j.org_id,j.project_id,j.id,j.input_revision,j.actor_id)));
$$;
revoke all on function private.layout_current(public.async_jobs) from public;
grant execute on function private.layout_current(public.async_jobs) to workbench_api;
