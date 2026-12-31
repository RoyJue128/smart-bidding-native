-- 在完整排版基线上一次建立终审、正式清单和归档关联，不重置既有版本。
-- 数据、租约门禁与权限同事务提交，失败可安全重放。
\set ON_ERROR_STOP on
begin;
select pg_advisory_xact_lock(hashtextextended('workbench:migrations',0));
select not exists (
    select from private.schema_migrations where version='007_review'
) as apply_review \gset
\if :apply_review
\ir ../schema/11_review.sql
insert into private.schema_migrations(version) values ('007_review');
\endif
commit;
