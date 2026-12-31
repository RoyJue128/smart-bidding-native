-- 仅为既有外发台账添加版本和受限写入口。旧行、索引、离线偏好和组织策略原样保留。
-- 持久栈重启按迁移版本重放，建角色或授权失败时连同表结构一起回滚。
\set ON_ERROR_STOP on
begin;
select pg_advisory_xact_lock(hashtextextended('workbench:migrations',0));
select not exists (
    select from private.schema_migrations where version='008_outbound'
) as apply_outbound \gset
\if :apply_outbound
\ir ../schema/12_outbound.sql
insert into private.schema_migrations(version) values ('008_outbound');
\endif
commit;
