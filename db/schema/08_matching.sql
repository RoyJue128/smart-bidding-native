-- 匹配与试算分开。所有写入都绑定组织、项目、选包、招标快照与规则版本。
-- 阶段二只追加事实，业务重算、取舍和阶段推进在同一事务内完成。
create table private.match_snapshots (
    id bigint generated always as identity primary key,
    org_id bigint not null references public.organizations(id),
    project_id bigint not null,revision bigint not null check(revision>0),
    tender_snapshot_id bigint not null,package_ref text not null check(length(package_ref)>0),
    rule_version int not null check(rule_version>=0),
    basis text not null check(basis ~ '^[0-9a-f]{64}$'),
    status text not null check(status in ('processing','ready','confirmed')),job_id bigint,
    actor_id uuid not null, created_at timestamptz not null default statement_timestamp(),
    total_wan numeric(14,2) not null,parts_wan numeric(14,2) not null,
    omitted_wan numeric(14,2) not null,rounding_accepted boolean not null,
    details jsonb not null check(jsonb_typeof(details)='object'),
    unique(org_id,id),unique(org_id,project_id,id),unique(org_id,project_id,revision,status),
    check(status<>'processing' or job_id is not null),
    check(total_wan>=0 and parts_wan>=0 and omitted_wan>=0),
    foreign key(org_id,project_id) references public.projects(org_id,id),
    foreign key(org_id,project_id,tender_snapshot_id)
        references private.tender_snapshots(org_id,project_id,id),
    foreign key(org_id,project_id,job_id,revision)
        references public.async_jobs(org_id,project_id,id,input_revision),
    foreign key(org_id,actor_id) references public.user_profiles(org_id,id)
);
create unique index match_final on private.match_snapshots(org_id,project_id,revision)
    where status<>'processing';
create index on private.match_snapshots(org_id,project_id,revision,id);
create index on private.match_snapshots(org_id,project_id,tender_snapshot_id);
create index on private.match_snapshots(org_id,actor_id);
create index on private.match_snapshots(org_id,job_id);
alter table private.match_snapshots enable row level security;
select private.isolate('private.match_snapshots',true);

-- 底表外键绑定真实原文行。没有对应原文的风险不生成假锚点。
create table public.clause_matches (
    id bigint generated always as identity primary key,
    org_id bigint not null references public.organizations(id),
    project_id bigint not null,snapshot_id bigint not null,revision bigint not null,
    clause_id bigint,finding_ref text not null,section_group text not null,
    matched_asset_ids bigint[] not null,
    risk_level text not null check(risk_level in ('red','amber','green')),
    decision_source text not null check(decision_source='rule'),
    rule_code text not null,rule_version int not null check(rule_version>=0),
    reasoning_chain jsonb not null,human_action text,human_reason text,
    confirmed_by uuid,confirmed_at timestamptz,
    unique(org_id,id),unique(org_id,snapshot_id,finding_ref),
    check((confirmed_by is null)=(confirmed_at is null)),
    check((human_action is null)=(confirmed_by is null)),
    check(human_action in ('added_asset','manual_note','referenced_history','deferred')),
    check(human_action<>'deferred' or length(regexp_replace(human_reason,'[[:space:]]','','g'))>=8),
    foreign key(org_id,project_id,snapshot_id)
        references private.match_snapshots(org_id,project_id,id),
    foreign key(org_id,project_id,clause_id) references public.tender_clauses(org_id,project_id,id),
    foreign key(org_id,confirmed_by) references public.user_profiles(org_id,id)
);
create index on public.clause_matches(org_id,project_id,snapshot_id);
create index on public.clause_matches(org_id,project_id,clause_id);
create index on public.clause_matches(org_id,project_id,risk_level);
create index on public.clause_matches(org_id,confirmed_by);
alter table public.clause_matches enable row level security;
select private.isolate('public.clause_matches',true);

-- 同一版本只写一次明细。配件计入配件组，不再次计入报价总额。
create table public.bid_pricing_items (
    id bigint generated always as identity primary key,
    org_id bigint not null references public.organizations(id),
    project_id bigint not null,revision bigint not null check(revision>0),snapshot_id bigint not null,
    line_no int not null check(line_no>0),item_name text not null check(trim(item_name)<>''),
    qty numeric(12,2) not null check(qty>0),unit_price_wan numeric(14,4) not null check(unit_price_wan>=0),
    subtotal_wan numeric(14,2) not null check(subtotal_wan=round(qty*unit_price_wan,2)),
    role text not null check(role in ('item','whole','part')),
    is_spare_part_group boolean generated always as (role='part') stored,
    unique(org_id,id),unique(org_id,project_id,revision,line_no),
    foreign key(org_id,project_id,snapshot_id) references private.match_snapshots(org_id,project_id,id)
);
create unique index one_whole on public.bid_pricing_items(org_id,project_id,revision) where role='whole';
create index on public.bid_pricing_items(org_id,project_id,snapshot_id);
alter table public.bid_pricing_items enable row level security;
select private.isolate('public.bid_pricing_items',true);

-- 资料和历史块都引用不可变的原件版本。人工补录的合同条件仅对本次材料版本有效。
create table private.match_bindings (
    id bigint generated always as identity primary key,
    org_id bigint not null references public.organizations(id),
    project_id bigint not null,snapshot_id bigint not null,asset_id bigint,history_id bigint,
    source_version int not null check(source_version>0),page_no int check(page_no>0),
    usage text not null check(usage in ('material','evidence','candidate','decision')),
    finding_ref text not null,purpose text not null,
    signed_date date,voltage_kv numeric check(voltage_kv>0 and trunc(voltage_kv)=voltage_kv),
    scope text,unique(org_id,id),check(num_nonnulls(asset_id,history_id)=1),
    foreign key(org_id,project_id,snapshot_id) references private.match_snapshots(org_id,project_id,id),
    foreign key(org_id,asset_id,source_version) references private.library_versions(org_id,asset_id,version),
    foreign key(org_id,history_id,source_version)
        references private.library_versions(org_id,history_id,version)
);
create index on private.match_bindings(org_id,project_id,snapshot_id);
create index on private.match_bindings(org_id,asset_id,source_version);
create index on private.match_bindings(org_id,history_id,source_version);
alter table private.match_bindings enable row level security;
select private.isolate('private.match_bindings',true);
revoke select on public.clause_matches,public.bid_pricing_items,
    private.match_snapshots,private.match_bindings from authenticated;
grant select on public.clause_matches,public.bid_pricing_items,
    private.match_snapshots,private.match_bindings to workbench_api;

-- 规则重算不能从旧匹配表起查，首轮尚无结果的项目也要进入范围。
create view private.matchable_projects with (security_invoker=true) as
select p.org_id,p.id as project_id,p.revision,p.bid_deadline,
       s.id as tender_snapshot_id,s.selected_package as package_ref
from public.projects p
join public.project_stage_states first_stage on (first_stage.org_id,first_stage.project_id)=
    (p.org_id,p.id) and first_stage.stage_no=1 and first_stage.state='confirmed'
join public.project_stage_states final_stage on (final_stage.org_id,final_stage.project_id)=
    (p.org_id,p.id) and final_stage.stage_no=6 and final_stage.state<>'confirmed'
join lateral (select t.id,t.selected_package,t.phase,t.details,t.states
    from private.tender_snapshots t where (t.org_id,t.project_id,t.revision)=(p.org_id,p.id,p.revision)
    order by t.id desc limit 1) s on true
where p.status in ('drafting','review') and not p.is_historical_archive
  and first_stage.input_revision=p.revision and s.states[1]='confirmed'
  and s.states[6]<>'confirmed' and (s.details->>'revision')::bigint=p.revision
  and (s.details->>'project')::bigint=p.id and s.details->>'status'='ready'
  and s.phase='ready' and s.selected_package<>'' and s.selected_package=s.details->>'package'
  and exists (select from jsonb_array_elements(s.details->'packages') k
      where k->>'ref'=s.selected_package and k->>'name'=p.selected_package_name)
  and jsonb_array_length(s.details->'documents')>0
  and not exists (select from jsonb_array_elements(s.details->'documents') d
      where not exists (select from public.tender_documents t join public.file_objects f
        on (f.org_id,f.project_id,f.id,f.revision)=(t.org_id,t.project_id,t.file_id,t.revision)
        where (t.org_id,t.project_id,t.id)=(p.org_id,p.id,(d->>'id')::bigint)
          and f.active and t.file_id=(d->>'file_id')::bigint and f.revision=(d->>'file_revision')::bigint
          and t.page_count>0 and t.page_count=(d->>'pages')::int));

-- 原件换版、停用或撤销复核会令在途任务失效。仍可追溯旧快照中的拒绝依据。
create view private.match_sources with (security_invoker=true) as
select a.org_id,'asset'::text as kind,a.id,a.version
from public.kb_assets a join private.library_versions v
  on (v.org_id,v.asset_id,v.version,v.file_id)=(a.org_id,a.id,a.version,a.file_id)
join public.file_objects f on (f.org_id,f.id)=(v.org_id,v.file_id)
where a.active and f.active and a.ocr_review_status='ready'
union all
select h.org_id,'history',h.id,h.version
from public.history_bids h join private.library_versions v
  on (v.org_id,v.history_id,v.version,v.file_id)=(h.org_id,h.id,h.version,h.file_id)
join public.file_objects f on (f.org_id,f.id)=(v.org_id,v.file_id)
where h.active and f.active and h.status='ready' and h.sanitized_legacy_entities;

-- 证书同时满足知识库资格及投标截止日，截止日未明确不得作为合格候选。
create view private.match_candidates with (security_invoker=true) as
select p.org_id,p.project_id,p.revision,s.kind,s.id,s.version
from private.matchable_projects p join private.eligible_sources s on s.org_id=p.org_id
join private.match_sources v on (v.org_id,v.kind,v.id,v.version)=(s.org_id,s.kind,s.id,s.version)
left join public.kb_assets a on s.kind='asset' and (a.org_id,a.id,a.version)=(s.org_id,s.id,s.version)
where s.kind='history' or a.asset_type not in ('qualification','company')
    or case when private.certificate_current(a.structured_meta->>'expires')
        then (a.structured_meta->>'expires')::date >= (p.bid_deadline at time zone 'Asia/Shanghai')::date
        else false end;
revoke all on private.match_sources,private.matchable_projects,private.match_candidates
    from public,anon,authenticated;
grant select on private.match_sources,private.matchable_projects,private.match_candidates
    to workbench_api;

create function private.match_current(j public.async_jobs) returns boolean
language sql stable set search_path='' as $$
    select j.job_type<>'match_recalculate' or exists (
        select from private.matchable_projects p join private.match_snapshots m
        on (p.org_id,p.project_id,p.revision,p.package_ref,p.tender_snapshot_id)=
           (m.org_id,m.project_id,m.revision,m.package_ref,m.tender_snapshot_id)
        where (m.org_id,m.project_id,m.revision,m.job_id)=(j.org_id,j.project_id,j.input_revision,j.id)
          and m.status='processing' and private.active_colleague(j.actor_id)
          and not exists (
              select from private.match_bindings b where b.org_id=m.org_id and b.snapshot_id=m.id
              and not exists (
                  select from private.match_sources v
                  where (v.org_id,v.kind,v.id,v.version)=(b.org_id,
                      case when b.asset_id is null then 'history' else 'asset' end,
                      coalesce(b.asset_id,b.history_id),b.source_version)))
          and m.rule_version=coalesce((
              select max(version) from public.rule_configs r where r.org_id=m.org_id),0))
$$;
revoke all on function private.match_current(public.async_jobs) from public;
grant execute on function private.match_current(public.async_jobs) to workbench_api;
