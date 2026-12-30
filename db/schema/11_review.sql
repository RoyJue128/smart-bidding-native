-- 每次扫描独立编号。报告、决定、正式清单和归档绑定只追加，保留原始输入版。
-- 上传件、草稿和定稿从不共用对象键。历史副本允许撤下，不能级联删除任何定稿。
create table private.review_events (
    id bigint generated always as identity primary key,
    org_id bigint not null, project_id bigint not null, input_revision bigint not null,
    review_id bigint not null, job_id bigint not null, actor_id uuid not null,
    status text not null check(status in ('processing','ready','exporting','published')),
    details jsonb not null check(jsonb_typeof(details)='object'),
    created_at timestamptz not null default statement_timestamp(),
    unique(org_id,project_id,job_id,status),
    foreign key(org_id,project_id,input_revision)
        references public.layout_configs(org_id,project_id,input_revision),
    foreign key(org_id,project_id,review_id,input_revision)
        references public.async_jobs(org_id,project_id,id,input_revision),
    foreign key(org_id,project_id,job_id,input_revision)
        references public.async_jobs(org_id,project_id,id,input_revision),
    foreign key(org_id,actor_id) references public.user_profiles(org_id,id),
    check((status in ('processing','ready'))=(review_id=job_id)),
    check(details->>'status'=status and (details->>'revision')::bigint=input_revision)
);
create index on private.review_events(org_id,project_id,id desc);
create index on private.review_events(org_id,project_id,review_id);
create index on private.review_events(org_id,actor_id);

create table public.review_decisions (
    id bigint generated always as identity primary key,
    org_id bigint not null, project_id bigint not null, input_revision bigint not null,
    review_id bigint not null, reviewer_id uuid not null, request_id uuid not null,
    decision text not null check(decision in ('waive','publish')),
    issue_ref text not null, issue_refs jsonb not null, waived_clause_ids bigint[] not null,
    reason text not null, actor_alias text not null, created_at timestamptz not null default clock_timestamp(),
    snapshot_export_path text,
    unique(org_id,project_id,id),unique(org_id,review_id,decision,issue_ref),
    unique(org_id,reviewer_id,request_id),
    foreign key(org_id,project_id,review_id,input_revision)
        references public.async_jobs(org_id,project_id,id,input_revision),
    foreign key(org_id,reviewer_id) references public.user_profiles(org_id,id),
    check(jsonb_typeof(issue_refs)='array'),
    check(case when decision='waive' then
          issue_ref<>'' and length(regexp_replace(reason,'[[:space:]　]','','g'))>=8
          and snapshot_export_path is null
        else issue_ref='' and snapshot_export_path is not null end)
);

create table public.export_snapshots (
    id bigint generated always as identity primary key,
    org_id bigint not null, project_id bigint not null, input_revision bigint not null,
    review_id bigint not null, job_id bigint not null, claim_revision bigint not null,
    request_id uuid not null, created_by uuid not null, decision_id bigint not null,
    package_ref text not null, package_name text not null, proof_id text not null,
    manifest jsonb not null check(jsonb_typeof(manifest)='object'),
    published_tx xid8 not null default pg_current_xact_id(),
    created_at timestamptz not null default statement_timestamp(),
    unique(org_id,request_id),unique(org_id,project_id,input_revision),
    unique(org_id,project_id,id,input_revision),unique(org_id,job_id),
    unique(org_id,project_id,decision_id),
    foreign key(org_id,project_id,input_revision)
        references public.layout_configs(org_id,project_id,input_revision),
    foreign key(org_id,project_id,review_id,input_revision)
        references public.async_jobs(org_id,project_id,id,input_revision),
    foreign key(org_id,project_id,job_id,input_revision)
        references public.async_jobs(org_id,project_id,id,input_revision),
    foreign key(org_id,project_id,decision_id)
        references public.review_decisions(org_id,project_id,id),
    foreign key(org_id,created_by) references public.user_profiles(org_id,id)
);
create index on public.export_snapshots(org_id,project_id,review_id);
create index on public.export_snapshots(org_id,created_by);

create table private.export_objects (
    org_id bigint not null, project_id bigint not null, input_revision bigint not null,
    snapshot_id bigint not null, file_id bigint not null, object_key text not null,
    format text not null check(format in ('docx','pdf')),
    sha256 text not null check(sha256 ~ '^[0-9a-f]{64}$'),
    byte_count int not null check(byte_count between 1 and 52428800),
    primary key(org_id,snapshot_id,format),unique(org_id,file_id),
    unique(org_id,project_id,snapshot_id,format,sha256,byte_count),
    foreign key(org_id,project_id,snapshot_id,input_revision)
        references public.export_snapshots(org_id,project_id,id,input_revision),
    foreign key(org_id,project_id,file_id,object_key,input_revision)
        references public.file_objects(org_id,project_id,id,object_key,revision)
);

create table private.project_archives (
    org_id bigint not null, project_id bigint not null, revision bigint not null,
    actor_id uuid not null,request_id uuid not null,
    mode text not null check(mode in ('submitted','abandoned')),
    snapshot_id bigint,format text,sha256 text,byte_count int,
    history_id bigint,copy_id bigint,job_id bigint,created_at timestamptz not null default now(),
    primary key(org_id,project_id),unique(org_id,actor_id,request_id),
    unique(org_id,history_id),unique(org_id,copy_id),
    foreign key(org_id,project_id) references public.projects(org_id,id),
    foreign key(org_id,actor_id) references public.user_profiles(org_id,id),
    foreign key(org_id,project_id,snapshot_id,format,sha256,byte_count)
        references private.export_objects(org_id,project_id,snapshot_id,format,sha256,byte_count),
    foreign key(org_id,history_id) references public.history_bids(org_id,id),
    foreign key(org_id,copy_id) references public.file_objects(org_id,id),
    foreign key(org_id,job_id) references public.async_jobs(org_id,id),
    check(num_nonnulls(snapshot_id,format,sha256,byte_count,history_id,copy_id,job_id)=
        case when mode='submitted' then 7 else 0 end)
);

alter table private.review_events enable row level security;
alter table public.review_decisions enable row level security;
alter table public.export_snapshots enable row level security;
alter table private.export_objects enable row level security;
alter table private.project_archives enable row level security;
select private.isolate('private.review_events',true);
select private.isolate('public.review_decisions',true);
select private.isolate('public.export_snapshots',true);
select private.isolate('private.export_objects',true);
select private.isolate('private.project_archives',true);
revoke select on private.review_events,public.review_decisions,public.export_snapshots,
    private.export_objects,private.project_archives from authenticated;
grant select on private.review_events,public.review_decisions,public.export_snapshots,
    private.export_objects,private.project_archives to workbench_api;

-- 同一输入版仅允许进入终审。前五阶段、书稿和引用必须与确认时完全一致。
create or replace view private.layout_inputs with (security_invoker=true) as
select s.org_id,s.project_id,s.revision,s.id as snapshot_id,s.package_ref
from private.section_snapshots s join private.section_projects p
  on (s.org_id,s.project_id,s.revision,s.package_ref,s.match_snapshot_id,s.rule_version)=
     (p.org_id,p.project_id,p.revision,p.package_ref,p.match_snapshot_id,p.rule_version)
where s.states[1:4]=array['confirmed','confirmed','confirmed','confirmed']
  and s.states[6]<>'confirmed' and s.states[5]<>'locked'
  and s.states=array(select case when a.stage_no=6 and a.state='in_progress'
              and s.states[5]='confirmed' and s.states[6] in ('not_started','needs_review')
              then s.states[6] else a.state end from public.project_stage_states a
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

-- 同版重扫通过最新事件序号隔离。扫描、豁免和导出不得改变输入版。
create function private.review_current(j public.async_jobs) returns boolean
language sql stable set search_path='' as $$
    select case when j.job_type not in ('review_scan','final_export') then true
    else private.active_colleague(j.actor_id) and exists (
        select from (
            select e.* from private.review_events e
            where (e.org_id,e.project_id)=(j.org_id,j.project_id)
            order by e.id desc limit 1
        ) r join private.current_layouts c on (c.org_id,c.project_id,c.input_revision)=
            (r.org_id,r.project_id,r.input_revision)
        join public.layout_configs l on (l.org_id,l.id)=(c.org_id,c.id)
        join public.project_stage_states a on (a.org_id,a.project_id)=(r.org_id,r.project_id)
        where (r.job_id,r.actor_id,r.input_revision)=(j.id,j.actor_id,j.input_revision)
          and a.stage_no=6 and a.state='in_progress' and c.status='confirmed'
          and l.last_diff_chars=0 and l.details->'proof'->>'digest'=r.details->>'proof'
          and l.details->>'package'=r.details->>'package'
          and ((j.job_type='review_scan' and r.status in ('processing','ready'))
            or (j.job_type='final_export' and r.status='exporting'))) end;
$$;

-- 发布会先推进项目版。只有持有本次领取、在本次事务刚刚发布的任务可以随后成功结束。
create function private.finishing_export(j public.async_jobs) returns boolean
language sql stable set search_path='' as $$
    select j.job_type='final_export' and private.active_colleague(j.actor_id) and exists (
        select from public.export_snapshots x join public.projects p
          on (p.org_id,p.id)=(x.org_id,x.project_id)
        where (x.org_id,x.project_id,x.job_id,x.input_revision,x.claim_revision,x.created_by)=
              (j.org_id,j.project_id,j.id,j.input_revision,j.revision,j.actor_id)
          and x.published_tx=pg_current_xact_id_if_assigned()
          and p.revision=x.input_revision+1 and p.selected_package_name=x.package_name);
$$;
revoke all on function private.review_current(public.async_jobs),
    private.finishing_export(public.async_jobs) from public;
grant execute on function private.review_current(public.async_jobs),
    private.finishing_export(public.async_jobs) to workbench_api;
