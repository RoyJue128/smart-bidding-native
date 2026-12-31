-- 业务规则按组织不可变地追加。限价比例保持十进制定点精度。
-- 查询时复核最新规则、成员、私桶对象、来源版本及历史清洗标志。
create table public.rule_configs (
    id bigint generated always as identity primary key,
    org_id bigint not null references public.organizations(id),
    version int not null check(version>0), cert_warn_days int not null check(cert_warn_days between 1 and 730),
    star_symbols text[] not null, limit_warn_pct numeric(5,2) not null check(limit_warn_pct between 50 and 100),
    required_pages text[] not null, unique(org_id,id), unique(org_id,version),
    check(cardinality(star_symbols)>0 and star_symbols <@ array['*','★','▲']),
    check(cardinality(required_pages)>0 and required_pages <@ array['stamp','date','scope'])
);
alter table public.rule_configs enable row level security;
select private.isolate('public.rule_configs',true);

-- 到期日当天仍有效。警告天数只影响提醒，非法或缺失日期一律不参与证照召回。
create function private.certificate_current(expires text) returns boolean
language sql stable set search_path='' as $$
    select case when expires ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}$'
        and pg_input_is_valid(expires,'date')
        then expires::date >= (statement_timestamp() at time zone 'Asia/Shanghai')::date
        else false end
$$;
revoke all on function private.certificate_current(text) from public;
grant execute on function private.certificate_current(text) to workbench_api;

-- 发布与查询共用资格边界。签发日、预警阈值和事务开始时刻都不能代替当前业务日。
create view private.indexable_sources with (security_invoker=true) as
select a.org_id,'asset'::text as kind,a.id,a.version
from public.kb_assets a join public.file_objects f on (f.org_id,f.id)=(a.org_id,a.file_id)
where a.active and f.active and a.ocr_review_status='ready'
  and (a.asset_type not in ('company','qualification')
       or private.certificate_current(a.structured_meta->>'expires'))
union all
select h.org_id,'history',h.id,h.version
from public.history_bids h join public.file_objects f on (f.org_id,f.id)=(h.org_id,h.file_id)
where h.active and f.active and h.status='ready' and h.sanitized_legacy_entities;
revoke all on private.indexable_sources from public,authenticated,anon;
grant select on private.indexable_sources to workbench_api;
create policy current_source on public.knowledge_embeddings as restrictive
    for insert to workbench_api with check (exists (
        select from private.indexable_sources s where (s.org_id,s.kind,s.id,s.version)=
        (knowledge_embeddings.org_id,source_type,source_id,source_version)));

-- 合同关键页随组织规则变化，按当前规则过滤，放宽页要求时无需重新生成向量。
create view private.eligible_sources with (security_invoker=true) as
select s.* from private.indexable_sources s
where s.kind='history' or exists (
    select from public.kb_assets a where (a.org_id,a.id,a.version)=(s.org_id,s.id,s.version)
    and (a.asset_type<>'contract' or not exists (
        select from unnest(coalesce((select required_pages from public.rule_configs r
          where r.org_id=a.org_id order by r.version desc limit 1),
          array['stamp','date','scope'])) as required(page)
        where not case when (a.structured_meta ->> required.page) ~ '^[1-9][0-9]{0,3}$'
          then (a.structured_meta ->> required.page)::int<=a.pages else false end)));
revoke all on private.eligible_sources from public,authenticated,anon;
grant select on private.eligible_sources to workbench_api;
