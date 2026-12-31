-- 两库各自拥有稳定的业务编号。版本切换保留原件绑定，索引仅指向当前有效版本。
-- 不保存原始文件字节、用户文件名或未清洗的历史正文。
alter table public.file_objects add unique(org_id,id,object_key);
create table public.kb_nodes (
    id bigint generated always as identity primary key,
    org_id bigint not null references public.organizations(id),
    category_tab text not null check(category_tab in
        ('company','qualification','contract','product','template')),
    parent_id bigint, title text not null, wiki_markdown text not null default '',
    unique(org_id,id), unique(org_id,id,category_tab),
    foreign key(org_id,parent_id,category_tab) references public.kb_nodes(org_id,id,category_tab),
    check(parent_id is null or parent_id<id)
);
create unique index kb_roots on public.kb_nodes(org_id,category_tab) where parent_id is null;
create index on public.kb_nodes(org_id,parent_id,category_tab);
alter table public.kb_nodes enable row level security;
select private.isolate('public.kb_nodes',true);

create table public.kb_assets (
    id bigint generated always as identity primary key,
    org_id bigint not null references public.organizations(id),
    asset_key uuid not null default gen_random_uuid(), version int not null check(version>0),
    node_id bigint not null, asset_type text not null,
    title text not null check(length(trim(title))>0), mime text not null,
    file_id bigint not null, storage_path text not null, job_id bigint,
    pages int not null check(pages>=0),
    ocr_review_status text not null check(ocr_review_status in
        ('processing','pending_review','indexing','ready','blocked')),
    structured_meta jsonb not null check(jsonb_typeof(structured_meta)='object'),
    field_values jsonb not null check(jsonb_typeof(field_values)='array'),
    reusable_blocks jsonb not null check(jsonb_typeof(reusable_blocks)='array'),
    active boolean not null default true, unique(org_id,id), unique(org_id,asset_key,version),
    foreign key(org_id,node_id,asset_type) references public.kb_nodes(org_id,id,category_tab),
    foreign key(org_id,file_id,storage_path) references public.file_objects(org_id,id,object_key),
    foreign key(org_id,job_id) references public.async_jobs(org_id,id)
);
create index on public.kb_assets(org_id,node_id,asset_type);
create index on public.kb_assets(org_id,file_id,storage_path);
create index on public.kb_assets(org_id,job_id);
create index on public.kb_assets using gin (structured_meta jsonb_path_ops);
alter table public.kb_assets enable row level security;
select private.isolate('public.kb_assets');

create table public.history_bids (
    id bigint generated always as identity primary key,
    org_id bigint not null references public.organizations(id),
    project_id bigint, source_kind text not null check(source_kind in ('local_upload','system_archive')),
    bid_outcome text not null check(bid_outcome in ('won','submitted','lost')),
    bid_code text not null, submitted_at date,
    title text not null check(length(trim(title))>0), mime text not null,
    file_id bigint not null, storage_path text not null, job_id bigint,
    version int not null check(version>0), pages int not null check(pages>=0),
    status text not null check(status in ('processing','pending_review','indexing','ready','blocked')),
    reusable_blocks jsonb not null check(jsonb_typeof(reusable_blocks)='array'),
    sanitized_legacy_entities boolean not null default false,
    active boolean not null default true, unique(org_id,id), unique(org_id,project_id),
    foreign key(org_id,project_id) references public.projects(org_id,id),
    foreign key(org_id,file_id,storage_path) references public.file_objects(org_id,id,object_key),
    foreign key(org_id,job_id) references public.async_jobs(org_id,id),
    check((source_kind='system_archive')=(project_id is not null)),
    check(sanitized_legacy_entities or reusable_blocks='[]'::jsonb)
);
create index on public.history_bids(org_id,source_kind,bid_outcome,submitted_at);
create index on public.history_bids(org_id,file_id,storage_path);
create index on public.history_bids(org_id,job_id);
alter table public.history_bids enable row level security;
select private.isolate('public.history_bids');

-- 独立的只追加绑定表保留替换前版本，删除仅停用当前对象。
create table private.library_versions (
    id bigint generated always as identity primary key,
    org_id bigint not null references public.organizations(id),
    asset_id bigint, history_id bigint, file_id bigint not null, version int not null,
    unique(org_id,id), unique(org_id,asset_id,version), unique(org_id,history_id,version),
    foreign key(org_id,asset_id) references public.kb_assets(org_id,id),
    foreign key(org_id,history_id) references public.history_bids(org_id,id),
    foreign key(org_id,file_id) references public.file_objects(org_id,id),
    check(num_nonnulls(asset_id,history_id)=1)
);
create index on private.library_versions(org_id,file_id);
alter table private.library_versions enable row level security;
select private.isolate('private.library_versions',true);
revoke select on private.library_versions from authenticated;
grant select on private.library_versions to workbench_api;

-- 任务保留原输入版本。业务编号相同但任务或输入版本不再匹配时禁止发布。
alter table public.async_jobs
    add column asset_id bigint,
    add column history_id bigint,
    add foreign key(org_id,asset_id) references public.kb_assets(org_id,id),
    add foreign key(org_id,history_id) references public.history_bids(org_id,id),
    add check(num_nonnulls(project_id,asset_id,history_id)<=1),
    add check((job_type in ('asset_parse','asset_index'))=(asset_id is not null)),
    add check((job_type in ('history_parse','history_index'))=(history_id is not null));
create index on public.async_jobs(org_id,asset_id);
create index on public.async_jobs(org_id,history_id);
create function private.input_current(j public.async_jobs) returns boolean
language sql stable set search_path='' as $$
    select case
    when j.asset_id is not null then exists(
        select from public.kb_assets a join public.file_objects f
        on (f.org_id,f.id)=(a.org_id,a.file_id) and f.active
        where a.org_id=j.org_id and a.id=j.asset_id
        and a.job_id=j.id and a.version=j.input_revision and a.active)
    when j.history_id is not null then exists(
        select from public.history_bids h join public.file_objects f
        on (f.org_id,f.id)=(h.org_id,h.file_id) and f.active
        where h.org_id=j.org_id and h.id=j.history_id
        and h.job_id=j.id and h.version=j.input_revision and h.active)
    else j.project_id is null or exists(
        select from public.projects p where p.org_id=j.org_id and p.id=j.project_id
        and p.revision=j.input_revision) end
$$;
revoke all on function private.input_current(public.async_jobs) from public;
grant execute on function private.input_current(public.async_jobs) to workbench_api;

create table public.knowledge_embeddings (
    id bigint generated always as identity primary key,
    org_id bigint not null references public.organizations(id),
    source_type text not null check(source_type in ('asset','history')),
    source_id bigint not null, source_version int not null check(source_version>0),
    asset_id bigint generated always as (case when source_type='asset' then source_id end) stored,
    history_id bigint generated always as (case when source_type='history' then source_id end) stored,
    chunk_index int not null check(chunk_index>=0), content_excerpt text not null,
    embedding vector(1536) not null, model_id text not null,
    unique(org_id,id), unique(org_id,source_type,source_id,source_version,chunk_index),
    foreign key(org_id,asset_id) references public.kb_assets(org_id,id),
    foreign key(org_id,history_id) references public.history_bids(org_id,id)
);
create index on public.knowledge_embeddings(org_id,asset_id);
create index on public.knowledge_embeddings(org_id,history_id);
create index on public.knowledge_embeddings using hnsw(embedding vector_cosine_ops);
alter table public.knowledge_embeddings enable row level security;
select private.isolate('public.knowledge_embeddings',true);
grant delete on public.knowledge_embeddings to workbench_api;
revoke select on public.knowledge_embeddings from authenticated;
grant select on public.knowledge_embeddings to workbench_api;

-- 换版、停用和同版本重算统一撤下旧块，触发器只处理变化前的精确来源版本。
create function private.withdraw_version() returns trigger
language plpgsql set search_path='' as $$
begin
    delete from public.knowledge_embeddings
    where org_id=old.org_id and source_type=tg_argv[0]
      and source_id=old.id and source_version=old.version;
    return new;
end $$;
revoke all on function private.withdraw_version() from public;
create trigger withdraw_asset after update on public.kb_assets
    for each row when (old.version<>new.version or not new.active
        or old.ocr_review_status<>new.ocr_review_status
        or old.reusable_blocks<>new.reusable_blocks)
    execute function private.withdraw_version('asset');
create trigger withdraw_history after update on public.history_bids
    for each row when (old.version<>new.version or not new.active
        or old.status<>new.status or old.reusable_blocks<>new.reusable_blocks
        or old.sanitized_legacy_entities<>new.sanitized_legacy_entities)
    execute function private.withdraw_version('history');
