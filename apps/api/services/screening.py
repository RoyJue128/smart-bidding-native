# 在已获权的单份文档原序内识别隔离范围与禁发名称。所有识别都在本机完成。
# 后续任务按最新授权快照重建只读副本，既不写回旧版，也不使用进程全局映射。
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Protocol, Self

from apps.api.domain.errors import BusinessError, Code
from apps.api.domain.online import Online
from apps.api.domain.records import Project
from apps.api.domain.tenders import Clause, Line, Tender


class _Screenable(Protocol):
    """筛查只判断是否在线，并将保护范围绑定到当前请求的副本。"""

    @property
    def online(self) -> Online | None: ...

    def with_names(
        self, private_names: tuple[str, ...], project_terms: tuple[str, ...]
    ) -> Self: ...


@dataclass(frozen=True)
class Screening:
    isolated: Callable[[tuple[Line, ...]], frozenset[str]]
    private_names: Callable[[tuple[Line, ...]], tuple[str, ...]]

    def blocked(self, lines: tuple[Line, ...]) -> frozenset[str]:
        """返回可信行号集。越界或非法回执拒绝，不能当成无风险。"""
        refs = self.isolated(lines)
        if type(refs) is not frozenset or not refs <= {line.ref for line in lines}:
            raise BusinessError(Code.BAD)
        return refs


def _documents(tender: Tender) -> dict[int, list[Clause]]:
    groups: dict[int, list[Clause]] = {doc.id: [] for doc in tender.documents}
    for row in tender.clauses:
        if row.document not in groups or row.line.package not in ("", tender.package):
            raise BusinessError(Code.DENIED)
        groups[row.document].append(row)
    for group in groups.values():
        group.sort(key=lambda row: int(row.line.ref))
    return groups


def protected(
    screen: Screening | None,
    project: Project,
    tender: Tender,
    incoming: tuple[Line, ...] = (),
    *,
    include_project: bool = True,
) -> tuple[Tender, tuple[str, ...]]:
    """从已授权版本生成技能专用副本与禁发词。按文档号和行号隔离，跨包或跨项目拒绝。"""
    if screen is None:
        return tender, ()
    if project.id != tender.project or not tender.package:
        raise BusinessError(Code.DENIED)
    names: list[str] = []
    blocked: set[str] = set()
    for group in _documents(tender).values():
        if not group:
            continue
        original = tuple(row.line for row in group)
        edited = tuple(replace(row.line, text=row.text) for row in group)
        # 原文和校正后的文字都可能包含跨行信息。只在副本上加标，不撤销已隔离的事实。
        for lines in (original,) if original == edited else (original, edited):
            names.extend(screen.private_names(lines))
            refs = screen.blocked(lines)
            blocked.update(row.id for row in group if row.line.ref in refs)
    if incoming:
        names.extend(screen.private_names(incoming))
    if include_project:
        names.extend((project.title, tender.tender_code))
    clauses = tuple(
        replace(row, isolated=True) if row.id in blocked else row for row in tender.clauses
    )
    return replace(tender, clauses=clauses), tuple(dict.fromkeys(n for n in names if n.strip()))


def bind[T: _Screenable](
    run: T,
    screen: Screening | None,
    project: Project,
    tender: Tender,
    incoming: tuple[Line, ...] = (),
) -> tuple[T, Tender]:
    """从本次授权的项目和招标快照分别绑定私名和项目词。在线缺少筛查即拒绝。"""
    if run.online is None:
        return run, tender
    if screen is None:
        raise BusinessError(Code.OFFLINE)
    safe, names = protected(screen, project, tender, incoming, include_project=False)
    terms = tuple(dict.fromkeys(t for t in (project.title, tender.tender_code) if t.strip()))
    return run.with_names(names, terms), safe
