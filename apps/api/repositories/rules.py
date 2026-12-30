# 按组织串行化规则写入，读取最新有效版本。百分比只经由十进制值存取。
# 规则范围、风险计算和业务重算由领域与服务负责。
from decimal import Decimal

from pydantic import TypeAdapter

from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.library import Rules
from apps.api.repositories.core import Scoped

ROW = TypeAdapter(tuple[int, int, list[str], Decimal, list[str]])


class RuleStore(Scoped):
    def rules(self, lock: bool = False) -> Rules:
        """输入是否加事务锁。返回最新组织规则或默认值。数据库失败中止事务。"""
        if lock:
            self.conn.execute("select pg_advisory_xact_lock(%s)", (self.actor.org,))
        row = self.conn.execute(
            """select version,cert_warn_days,star_symbols,limit_warn_pct,required_pages
               from public.rule_configs where org_id=%s order by version desc limit 1""",
            (self.actor.org,),
        ).fetchone()
        if not row:
            return Rules()
        version, days, stars, limit, pages = ROW.validate_python(row, strict=True)
        return Rules(version, days, tuple(stars), format(limit.normalize(), "f"), tuple(pages))

    def save_rules(self, rules: Rules) -> None:
        """只接受紧邻当前版本的新规则，无返回。版本过期抛 STALE。"""
        if self.rules(True).revision + 1 != rules.revision:
            raise BusinessError(Code.STALE)
        self.conn.execute(
            """insert into public.rule_configs(org_id,version,cert_warn_days,star_symbols,
               limit_warn_pct,required_pages) values (%s,%s,%s,%s,%s,%s)""",
            (
                self.actor.org,
                rules.revision,
                rules.cert_warn_days,
                list(rules.star_symbols),
                Decimal(rules.limit_warn_pct),
                list(rules.required_contract_pages),
            ),
        )
