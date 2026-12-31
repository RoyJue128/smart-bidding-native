-- 在 M4 库追加章节与版本数据，重复执行不重算项目或改写快照。
-- 数据与可见性策略在同一事务内生效。
\set ON_ERROR_STOP on
begin;
select pg_advisory_xact_lock(hashtextextended('workbench:migrations',0));
select not exists (
    select from private.schema_migrations where version='005_sections'
) as apply_matching \gset
\if :apply_matching
\ir ../schema/09_sections.sql
insert into private.schema_migrations(version) values ('005_sections');
\endif
commit;
