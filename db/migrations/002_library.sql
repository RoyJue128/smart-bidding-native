-- M1 已初始化的独立库按版本推进。组织权限、索引与任务关联同一事务生效。
-- 已执行的迁移可重放，不清空任何已有数据。
\set ON_ERROR_STOP on
begin;
select pg_advisory_xact_lock(hashtextextended('workbench:migrations', 0));
select not exists (
    select from private.schema_migrations where version = '002_library'
) as apply_library \gset
\if :apply_library
create extension if not exists vector;
\ir ../schema/05_library.sql
\ir ../schema/06_rules.sql
insert into private.schema_migrations(version) values ('002_library');
\endif
commit;
