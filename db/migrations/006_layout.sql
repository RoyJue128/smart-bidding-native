-- 在阶段四书稿上增加排版版本和私桶绑定。重复执行不重置已存在的成果。
-- 策略、表、有效性视图和版本记录必须一起生效。
\set ON_ERROR_STOP on
begin;
select pg_advisory_xact_lock(hashtextextended('workbench:migrations',0));
select not exists (
    select from private.schema_migrations where version='006_layout'
) as apply_layout \gset
\if :apply_layout
\ir ../schema/10_layout.sql
insert into private.schema_migrations(version) values ('006_layout');
\endif
commit;
