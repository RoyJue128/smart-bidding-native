-- 同一私桶对象只能绑定同组织、同项目、同版本的原件。主文件只建一次。
-- 正文只保留在授权范围内，业务日志和任务检查点不得包含原文。
alter table public.file_objects add unique(org_id,project_id,id,object_key,revision);
create table public.tender_documents (
    id bigint generated always as identity primary key,
    org_id bigint not null references public.organizations(id),
    project_id bigint not null, file_id bigint not null, revision bigint not null check(revision>0),
    doc_kind text not null check(doc_kind in ('primary_tender','addendum')),
    mime text not null check(mime in
        ('application/pdf','application/vnd.openxmlformats-officedocument.wordprocessingml.document')),
    storage_path text not null, file_hash text not null check(file_hash ~ '^[a-f0-9]{64}$'),
    page_count int not null default 0 check(page_count between 0 and 2000),
    ocr_confidence numeric(5,4) check(ocr_confidence between 0 and 1),
    unique(org_id,id),unique(org_id,project_id,id),unique(org_id,project_id,id,storage_path),
    unique(org_id,project_id,doc_kind,file_hash),unique(org_id,file_id),
    foreign key(org_id,project_id) references public.projects(org_id,id),
    foreign key(org_id,project_id,file_id,storage_path,revision)
        references public.file_objects(org_id,project_id,id,object_key,revision)
);
create unique index tender_primary on public.tender_documents(org_id,project_id)
    where doc_kind='primary_tender';
create index on public.tender_documents(org_id,project_id,file_id,storage_path,revision);
alter table public.tender_documents enable row level security;
select private.isolate('public.tender_documents',true);
grant update(page_count,ocr_confidence) on public.tender_documents to workbench_api;

-- 只有实际发生变化的条款生成新记录，原文锚点与人工更正分开保存。
create table public.tender_clauses (
    id bigint generated always as identity primary key,
    org_id bigint not null references public.organizations(id),
    project_id bigint not null,doc_id bigint not null,clause_ref text not null,
    package_ref text not null,section_group text not null,
    table_key text not null check(table_key in
        ('metadata','redlines','scoring','qualification','supply','templates')),
    chapter text not null,clause_no text not null,page_no int check(page_no between 1 and 2000),
    anchor jsonb not null check(jsonb_typeof(anchor)='object'),
    is_star_clause boolean not null,confidence numeric(5,2) check(confidence between 0 and 100),
    requirement_text text not null,structured_constraint jsonb not null,
    source_type text not null check(source_type in ('rule','ai')),confirmed boolean not null,
    fingerprint text not null check(fingerprint ~ '^[a-f0-9]{64}$'),
    unique(org_id,id),unique(org_id,project_id,id),
    unique(org_id,project_id,doc_id,clause_ref,fingerprint),
    foreign key(org_id,project_id,doc_id) references public.tender_documents(org_id,project_id,id)
);
create index on public.tender_clauses(org_id,doc_id,package_ref,section_group);
alter table public.tender_clauses enable row level security;
select private.isolate('public.tender_clauses',true);

create table public.tender_official_templates (
    id bigint generated always as identity primary key,
    org_id bigint not null references public.organizations(id),
    project_id bigint not null,doc_id bigint not null,template_code text not null,
    template_name text not null,storage_path text not null,field_schema jsonb not null,
    unique(org_id,id),unique(org_id,doc_id,template_code),
    foreign key(org_id,project_id,doc_id,storage_path)
        references public.tender_documents(org_id,project_id,id,storage_path)
);
create index on public.tender_official_templates(org_id,project_id,doc_id,storage_path);
alter table public.tender_official_templates enable row level security;
select private.isolate('public.tender_official_templates',true);

-- 异步发布与领取使用同一项目版本，两个时点均可追溯，取最新的序号。
create table private.tender_snapshots (
    id bigint generated always as identity primary key,
    org_id bigint not null references public.organizations(id),
    project_id bigint not null,revision bigint not null check(revision>0),
    phase text not null check(phase in
        ('scanning','choose_package','decomposing','ready','updating','review_delta')),
    selected_package text not null,details jsonb not null,states text[] not null,
    actor_id uuid not null,created_at timestamptz not null default statement_timestamp(),
    unique(org_id,id),unique(org_id,project_id,id),unique(org_id,project_id,revision,phase),
    check(cardinality(states)=6),check(jsonb_typeof(details)='object'),
    foreign key(org_id,project_id) references public.projects(org_id,id),
    foreign key(org_id,actor_id) references public.user_profiles(org_id,id)
);
create index on private.tender_snapshots(org_id,project_id,revision,id);
create index on private.tender_snapshots(org_id,actor_id);

create table private.tender_members (
    id bigint generated always as identity primary key,
    org_id bigint not null references public.organizations(id),
    project_id bigint not null,snapshot_id bigint not null,clause_id bigint not null,
    position int not null check(position>=0),
    unique(org_id,id),unique(org_id,snapshot_id,position),unique(org_id,snapshot_id,clause_id),
    foreign key(org_id,project_id,snapshot_id) references private.tender_snapshots(org_id,project_id,id),
    foreign key(org_id,project_id,clause_id) references public.tender_clauses(org_id,project_id,id)
);
create index on private.tender_members(org_id,project_id,snapshot_id);
create index on private.tender_members(org_id,project_id,clause_id);

alter table public.async_jobs add unique(org_id,project_id,id,input_revision);
create table private.tender_inputs (
    id bigint generated always as identity primary key,
    org_id bigint not null references public.organizations(id),
    project_id bigint not null,revision bigint not null,doc_id bigint not null,job_id bigint not null,
    unique(org_id,id),unique(org_id,job_id),unique(org_id,project_id,revision),
    foreign key(org_id,project_id,doc_id) references public.tender_documents(org_id,project_id,id),
    foreign key(org_id,project_id,job_id,revision)
        references public.async_jobs(org_id,project_id,id,input_revision)
);
create index on private.tender_inputs(org_id,project_id,doc_id);

create table private.tender_reviews (
    id bigint generated always as identity primary key,
    org_id bigint not null references public.organizations(id),
    project_id bigint not null, revision bigint not null check(revision>0),
    request_id uuid not null,actor_id uuid not null,clause_ref text not null,
    action text not null check(action in ('single','edit','batch','revoke','add','replace','delete','stage')),
    created_at timestamptz not null default statement_timestamp(),
    unique(org_id,id),unique(org_id,actor_id,request_id,clause_ref),
    check((action='stage')=(clause_ref='')),
    foreign key(org_id,project_id) references public.projects(org_id,id),
    foreign key(org_id,actor_id) references public.user_profiles(org_id,id)
);
create index on private.tender_reviews(org_id,project_id,revision);

-- 结构化内表只允许服务角色访问。认证身份仍受实时成员状态与组织策略约束。
do $setup$
declare
    entity regclass;
begin
    foreach entity in array array['private.tender_inputs'::regclass,'private.tender_snapshots',
        'private.tender_reviews','private.tender_members'] loop
        execute format('alter table %s enable row level security',entity);
        perform private.isolate(entity,true);
        execute format('revoke select on %s from authenticated',entity);
        execute format('grant select on %s to workbench_api',entity);
    end loop;
end $setup$;
revoke select on public.tender_documents,public.tender_clauses,
    public.tender_official_templates from authenticated;
grant select on public.tender_documents,public.tender_clauses,
    public.tender_official_templates to workbench_api;

-- 原始任务的项目版本仍由 private.input_current 复核。额外验证标书任务和当前文件绑定。
create function private.tender_current(j public.async_jobs) returns boolean
language sql stable set search_path='' as $$
    select j.job_type not in ('tender_scan','tender_package','tender_addendum') or exists (
        select from private.tender_inputs i join public.tender_documents d
          on (d.org_id,d.project_id,d.id)=(i.org_id,i.project_id,i.doc_id)
        join public.file_objects f on (f.org_id,f.project_id,f.id,f.revision)=
          (d.org_id,d.project_id,d.file_id,d.revision)
        where (i.org_id,i.project_id,i.job_id,i.revision)=
              (j.org_id,j.project_id,j.id,j.input_revision) and f.active)
$$;
revoke all on function private.tender_current(public.async_jobs) from public;
grant execute on function private.tender_current(public.async_jobs) to workbench_api;
