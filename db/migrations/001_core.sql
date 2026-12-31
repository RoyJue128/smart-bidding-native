-- 在已初始化 Supabase Auth 和 Storage 的实例中以 psql 执行。
-- 由事务确保组织、项目和隔离规则一起生效。
\set ON_ERROR_STOP on
begin;
select pg_advisory_xact_lock(hashtextextended('workbench:migrations', 0));
create schema if not exists private;
revoke all on schema private from public;
create table if not exists private.schema_migrations (
    version text primary key,
    applied_at timestamptz not null default now()
);
revoke all on private.schema_migrations from public, anon, authenticated;
select not exists (
    select from private.schema_migrations where version = '001_core'
) as apply_core \gset
\if :apply_core
\ir ../schema/01_identity.sql
\ir ../schema/02_projects.sql
\ir ../schema/03_jobs_audit.sql
\ir ../schema/04_storage.sql
insert into private.schema_migrations(version) values ('001_core');
\endif
commit;
