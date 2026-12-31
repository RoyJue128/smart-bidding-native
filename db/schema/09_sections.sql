-- 阶段三、四以项目快照串起已确认的匹配、标包和来源。章节编号在同一项目内稳定。
-- 正文、建议分列保存，业务快照和正文历史只追加，移除章节不级联删除证据。
create table private.section_snapshots (
    id bigint generated always as identity primary key,
    org_id bigint not null references public.organizations(id),
    project_id bigint not null, revision bigint not null check(revision>0),
    package_ref text not null check(length(package_ref)>0),
    rule_version int not null check(rule_version>=0),match_snapshot_id bigint not null,
    actor_id uuid not null,created_at timestamptz not null default statement_timestamp(),
    details jsonb not null check(jsonb_typeof(details)='object'),
    states text[] not null check(cardinality(states)=6),
    job_id bigint, published boolean not null default false,
    unique(org_id,id),unique(org_id,project_id,id),
    unique(org_id,project_id,revision,published),
    foreign key(org_id,project_id,match_snapshot_id)
        references private.match_snapshots(org_id,project_id,id),
    foreign key(org_id,project_id,job_id,revision)
        references public.async_jobs(org_id,project_id,id,input_revision),
    foreign key(org_id,actor_id) references public.user_profiles(org_id,id)
);
create index on private.section_snapshots(org_id,project_id,match_snapshot_id);
create index on private.section_snapshots(org_id,actor_id);
create index on private.section_snapshots(org_id,job_id);
alter table private.section_snapshots enable row level security;
select private.isolate('private.section_snapshots',true);

create table public.bid_sections (
    id bigint generated always as identity primary key,
    org_id bigint not null references public.organizations(id),
    project_id bigint not null,section_ref text not null check(length(section_ref)>0),
    snapshot_id bigint not null,parent_id bigint,sort_order int not null check(sort_order>=0),
    title text not null,is_mandatory boolean not null,
    render_mode text not null check(render_mode in
        ('narrative','official_template','deterministic_table')),
    mapped_scoring_ids bigint[] not null,bound_asset_ids bigint[] not null,
    human_content text not null,ai_draft_content text not null,
    placeholder_count int not null check(placeholder_count>=0),
    content_sha256 text not null,confirmed boolean not null,
    version int not null check(version>=0),active boolean not null default true,
    unique(org_id,id),unique(org_id,project_id,id),unique(org_id,project_id,section_ref),
    check(parent_id is distinct from id),
    check(version>0 or human_content=''),
    check(content_sha256=encode(sha256(convert_to(human_content,'UTF8')),'hex')),
    check(render_mode='narrative' or ai_draft_content=''),
    foreign key(org_id,project_id) references public.projects(org_id,id),
    foreign key(org_id,project_id,parent_id) references public.bid_sections(org_id,project_id,id),
    foreign key(org_id,project_id,snapshot_id)
        references private.section_snapshots(org_id,project_id,id)
);
create index on public.bid_sections(org_id,project_id,parent_id,sort_order);
create index on public.bid_sections(org_id,project_id,snapshot_id);
alter table public.bid_sections enable row level security;
select private.isolate('public.bid_sections');

create table public.bid_section_versions (
    id bigint generated always as identity primary key,
    org_id bigint not null references public.organizations(id),
    project_id bigint not null,section_id bigint not null,snapshot_id bigint not null,
    version int not null check(version>0),human_content text not null,content_sha256 text not null,
    identical_to_version int,saved_by uuid not null,created_at timestamptz not null default statement_timestamp(),
    unique(org_id,id),unique(org_id,section_id,version),
    check(content_sha256=encode(sha256(convert_to(human_content,'UTF8')),'hex')),
    check(identical_to_version<version),
    foreign key(org_id,section_id,identical_to_version)
        references public.bid_section_versions(org_id,section_id,version),
    foreign key(org_id,project_id,section_id) references public.bid_sections(org_id,project_id,id),
    foreign key(org_id,project_id,snapshot_id)
        references private.section_snapshots(org_id,project_id,id),
    foreign key(org_id,saved_by) references public.user_profiles(org_id,id)
);
create index on public.bid_section_versions(org_id,project_id,snapshot_id);
create index on public.bid_section_versions(org_id,project_id,section_id);
create index on public.bid_section_versions(org_id,saved_by);
alter table public.bid_section_versions enable row level security;
select private.isolate('public.bid_section_versions',true);

-- 评分、法定范本绑定到真实条款行，资料、历史绑定到真实原件版本和适用块。
create table private.section_bindings (
    id bigint generated always as identity primary key,
    org_id bigint not null references public.organizations(id),
    project_id bigint not null,section_id bigint not null,snapshot_id bigint not null,
    purpose text not null,clause_id bigint,asset_id bigint,history_id bigint,
    source_version int check(source_version>0),page_no int check(page_no>0),
    chunk_index int check(chunk_index>=0),unique(org_id,id),
    check(num_nonnulls(clause_id,asset_id,history_id)=1),
    check((purpose in ('score','anchor') and clause_id is not null)
       or (purpose='history' and history_id is not null and page_no is not null)
       or (purpose='material' and asset_id is not null and page_no is not null)),
    check((clause_id is null)=(source_version is not null)),
    foreign key(org_id,project_id,section_id) references public.bid_sections(org_id,project_id,id),
    foreign key(org_id,project_id,snapshot_id)
        references private.section_snapshots(org_id,project_id,id),
    foreign key(org_id,project_id,clause_id) references public.tender_clauses(org_id,project_id,id),
    foreign key(org_id,asset_id,source_version) references private.library_versions(org_id,asset_id,version),
    foreign key(org_id,history_id,source_version)
        references private.library_versions(org_id,history_id,version)
);
create index on private.section_bindings(org_id,project_id,section_id);
create index on private.section_bindings(org_id,project_id,snapshot_id);
create index on private.section_bindings(org_id,project_id,clause_id);
create index on private.section_bindings(org_id,asset_id,source_version);
create index on private.section_bindings(org_id,history_id,source_version);
alter table private.section_bindings enable row level security;
select private.isolate('private.section_bindings',true);
revoke select on public.bid_sections,public.bid_section_versions,
    private.section_snapshots,private.section_bindings from authenticated;
grant select on public.bid_sections,public.bid_section_versions,
    private.section_snapshots,private.section_bindings to workbench_api;

-- 只接受仍有效的本包确认版本。曾被记录为不合格的材料可以追溯，不转为有效候选。
create view private.section_projects with (security_invoker=true) as
select p.org_id,p.project_id,p.revision,p.package_ref,p.tender_snapshot_id,
       m.id as match_snapshot_id,m.rule_version,m.basis
from private.matchable_projects p join private.match_snapshots m
    on (p.org_id,p.project_id,p.revision,p.package_ref,p.tender_snapshot_id)=
       (m.org_id,m.project_id,m.revision,m.package_ref,m.tender_snapshot_id)
join public.project_stage_states stage on (stage.org_id,stage.project_id)=(p.org_id,p.project_id)
where stage.stage_no=2 and stage.state='confirmed' and stage.input_revision=p.revision
    and m.status='confirmed' and m.rule_version=coalesce((
        select max(version) from public.rule_configs r where r.org_id=m.org_id),0)
    and not exists (
        select from private.match_bindings b where b.org_id=m.org_id and b.snapshot_id=m.id
          and b.usage in ('material','decision') and not exists (
              select from private.match_sources v
              where (v.org_id,v.kind,v.id,v.version)=(b.org_id,
                  case when b.asset_id is null then 'history' else 'asset' end,
                  coalesce(b.asset_id,b.history_id),b.source_version)));
revoke all on private.section_projects from public,anon,authenticated;
grant select on private.section_projects to workbench_api;

-- 历史只取在库的清洗块，索引中的页和正文都须与本版块一致。
create view private.section_history with (security_invoker=true) as
select h.org_id,h.id,h.version,e.chunk_index,(b.item->>'page')::int as page_no
from public.history_bids h join public.knowledge_embeddings e
  on (e.org_id,e.history_id,e.source_version)=(h.org_id,h.id,h.version)
join private.match_sources v on (v.org_id,v.kind,v.id,v.version)=(h.org_id,'history',h.id,h.version)
cross join lateral (select h.reusable_blocks->e.chunk_index as item) b
where h.active and h.status='ready' and h.sanitized_legacy_entities
  and e.content_excerpt=b.item->>'text' and length(trim(e.content_excerpt))>0
  and case when b.item->>'page' ~ '^[1-9][0-9]{0,3}$'
      then (b.item->>'page')::int<=h.pages else false end;
revoke all on private.section_history from public,anon,authenticated;
grant select on private.section_history to workbench_api;

-- 领取、续租、发布共享同一条件。项目或规则已推进、引用失效或发起人停用均不得沿用。
create function private.authoring_current(j public.async_jobs) returns boolean
language sql stable set search_path='' as $$
    select j.job_type not in ('outline_plan','chapter_draft') or exists (
        select from private.section_snapshots s join private.section_projects p
          on (p.org_id,p.project_id,p.revision,p.package_ref,p.match_snapshot_id,p.rule_version)=
             (s.org_id,s.project_id,s.revision,s.package_ref,s.match_snapshot_id,s.rule_version)
        where (s.org_id,s.project_id,s.revision,s.job_id,s.actor_id)=
              (j.org_id,j.project_id,j.input_revision,j.id,j.actor_id)
          and not s.published and s.details->>'task'=j.job_type and private.active_colleague(j.actor_id)
          and (j.job_type='outline_plan' or s.states[3]='confirmed')
          and s.states=array(select a.state from public.project_stage_states a
              where a.org_id=s.org_id and a.project_id=s.project_id order by a.stage_no)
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
                      and (b.chunk_index is null or h.chunk_index=b.chunk_index))))));
$$;
revoke all on function private.authoring_current(public.async_jobs) from public;
grant execute on function private.authoring_current(public.async_jobs) to workbench_api;
