-- 在 M2 库一次性创建招标版本与来源关系。启动重放保留现有项目和台账。
-- 不重建私桶，不改历史资料权限。
\set ON_ERROR_STOP on
begin;
select pg_advisory_xact_lock(hashtextextended('workbench:migrations', 0));
select not exists (
    select from private.schema_migrations where version='003_tenders'
) as apply_tenders \gset
\if :apply_tenders
\ir ../schema/07_tenders.sql
insert into private.schema_migrations(version) values ('003_tenders');
\endif
commit;
