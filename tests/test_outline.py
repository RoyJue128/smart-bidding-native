# 阶段三按实际评分锚点计数，一级目录与带证据映射不得被候选改写。
# 只使用可控的脱敏结构和代号。
from dataclasses import replace

import pytest

from apps.api.domain.authoring import Book, Node, Proposal, Root, Score, Section
from apps.api.domain.coverage import coverage, validate
from apps.api.domain.errors import BusinessError
from apps.api.domain.matches import Evidence
from apps.api.domain.planning import Mapping, combine

ROOT = Node("r-d1-1", "", "技术方案", anchor="d1-1", mandatory=True)
A = Node("u-" + "a" * 32, ROOT.id, "响应", ("d1-2",))
B = replace(A, id="u-" + "b" * 32, title="说明")
SCORES = ("d1-2", "d1-3")


def test_duplicate_and_incomplete() -> None:
    report = coverage((ROOT, A, B), (ROOT,), SCORES)
    assert (report.covered, report.percent, report.missing) == (1, "50.00", ("d1-3",))
    assert not report.ready
    complete = (ROOT, A, replace(B, scores=(SCORES[1],)))
    assert coverage(complete, (ROOT,), SCORES).ready
    assert not coverage(complete[1:], (ROOT,), SCORES).ready
    assert not coverage((*complete, replace(B, id="new", title="  ")), (ROOT,), SCORES).ready
    assert not coverage((ROOT,), (ROOT,), ()).ready


def test_lock_and_delete() -> None:
    before = (ROOT, A, B)
    validate(before, (ROOT, A), (ROOT,), SCORES, (), True)
    for invalid in (
        (ROOT, A),
        (replace(ROOT, title="改名"), A, B),
        (ROOT, A, A),
        (ROOT, replace(A, parent=B.id), B),
        (ROOT, A, replace(B, scores=("unknown",))),
    ):
        with pytest.raises(BusinessError):
            validate(before, invalid, (ROOT,), SCORES, (), False)


def test_proposal_keeps_the_original_score_and_source() -> None:
    book = Book(1, 1, "2", "a" * 64, (ROOT,), (Section(ROOT.id),))
    first = Evidence("asset", 1, 1, 1)
    second = Evidence("asset", 2, 2, 1)
    links = Mapping(
        (Root("r1", "technical"),),
        (Score("s1", "technical", ("a1",)), Score("s2", "technical", ("a2",))),
        {"r1": ROOT.id},
        {"s1": SCORES[0], "s2": SCORES[1]},
        {"a1": first, "a2": second},
    )
    item = Proposal("n1", "r1", "技术响应", ("s1",), ("a1",))
    result = combine(book, links, (item,))
    assert result.nodes[-1].assets == (first,)
    assert coverage(result.nodes, (ROOT,), SCORES).missing == ("d1-3",)
    assert combine(book, links, ()) == book
    for invalid in (
        replace(item, assets=("a2",)),
        replace(item, scores=("s3",)),
        replace(item, parent="r2"),
    ):
        with pytest.raises(BusinessError):
            combine(book, links, (invalid,))
    with pytest.raises(BusinessError):
        combine(book, replace(links, roots=(Root("r1", "service"),)), (item,))
