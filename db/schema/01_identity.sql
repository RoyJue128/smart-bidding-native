-- 组织根、Auth 成员和受控服务角色。普通成员没有自改组织或角色的入口。
-- 由本地数据库管理员在已配置 Supabase Auth 的空库中执行。
do $setup$
begin
    if not exists (select from pg_roles where rolname='workbench_api') then
        create role workbench_api nologin nobypassrls;
    end if;
end $setup$;
grant authenticated to workbench_api;
grant usage on schema public, private, auth to authenticated;
grant execute on function auth.uid() to authenticated;

create table public.organizations (
    id bigint generated always as identity primary key,
    org_id bigint generated always as (id) stored not null unique,
    name text not null check(length(name) between 1 and 80),
    created_at timestamptz not null default now()
);
create table public.user_profiles (
    id uuid primary key references auth.users(id),
    org_id bigint not null references public.organizations(id),
    role text not null check(role in ('specialist','supervisor','admin')),
    display_name_alias text not null check(length(display_name_alias) between 1 and 32),
    active boolean not null default true,
    unique(org_id,id)
);
create index on public.user_profiles (org_id,active);
alter table public.organizations enable row level security;
alter table public.user_profiles enable row level security;

-- Auth 后台也能直接封禁账号。逐语句查实时状态，不依赖令牌签发时的成员快照。
create function private.active_org(member_id uuid) returns bigint
language sql stable set search_path = '' as $$
    select p.org_id from public.user_profiles p
    join auth.users u on u.id = p.id
    where p.id = member_id and p.active and u.deleted_at is null
      and (u.banned_until is null or u.banned_until <= statement_timestamp())
$$;
revoke all on function private.active_org(uuid) from public, anon, authenticated;
create function private.member_org() returns bigint
language sql stable security definer set search_path = ''
as $$ select private.active_org((select auth.uid())) $$;
revoke all on function private.member_org() from public;
grant execute on function private.member_org() to authenticated;

-- 仅返回同组织且有效的判定，禁止按外部 ID 查询归属与停用原因。
create function private.active_colleague(member_id uuid) returns boolean
language sql stable security definer set search_path = ''
as $$ select coalesce(private.active_org(member_id) = private.member_org(), false) $$;
revoke all on function private.active_colleague(uuid) from public, anon, authenticated;
grant execute on function private.active_colleague(uuid) to workbench_api;

create policy member_organization on public.organizations for select to authenticated
    using (org_id=(select private.member_org()));
create policy member_directory on public.user_profiles for select to authenticated
    using (org_id=(select private.member_org()));
revoke all on public.organizations,public.user_profiles from public,anon,authenticated;
grant select on public.organizations,public.user_profiles to authenticated;

-- 仅部署迁移时使用。接口角色可写，普通令牌只能读本组织。
create function private.isolate(target regclass, append_only boolean default false)
returns void language plpgsql set search_path = '' as $$
begin
    execute format('revoke all on %s from public, anon, authenticated', target);
    execute format('grant select on %s to authenticated', target);
    execute format('grant insert on %s to workbench_api', target);
    if not append_only then
        execute format('grant update on %s to workbench_api', target);
    end if;
    execute format('create policy visible on %s for select to authenticated
        using (org_id=(select private.member_org()))', target);
    execute format('create policy controlled on %s for all to authenticated
        using (current_user = ''workbench_api'' and org_id=(select private.member_org()))
        with check (current_user = ''workbench_api'' and org_id=(select private.member_org()))', target);
end $$;
revoke all on function private.isolate(regclass,boolean) from public;
