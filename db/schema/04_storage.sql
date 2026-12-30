-- 原件仅能由服务经组织与有效记录双检后代理读取。
-- 普通登录令牌没有直接读写、生成链接或列目录的权限。
insert into storage.buckets(id,name,public)
values ('bid-private','bid-private',false)
on conflict(id) do update set public=false;
create table public.file_objects (
    id bigint generated always as identity primary key,
    org_id bigint not null references public.organizations(id),
    project_id bigint, object_key text not null unique,
    active boolean not null default true, revision bigint not null default 1 check(revision>0),
    unique(org_id,id),
    foreign key (org_id, project_id) references public.projects(org_id,id),
    check(object_key ~ ('^orgs/' || org_id::text || '/[0-9a-f]{32}$'))
);
create index on public.file_objects(org_id,project_id,active);
alter table public.file_objects enable row level security;
select private.isolate('public.file_objects');
alter table storage.buckets enable row level security;
create policy bid_bucket_restriction on storage.buckets as restrictive
    for all to anon, authenticated
    using (id <> 'bid-private')
    with check (id <> 'bid-private');
alter table storage.objects enable row level security;
create policy bid_private_restriction on storage.objects as restrictive
    for all to anon, authenticated
    using (bucket_id <> 'bid-private')
    with check (bucket_id <> 'bid-private');
