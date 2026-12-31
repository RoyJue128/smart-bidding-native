"""锁定终审人工作业与快照的最低条件。
在合入各支线前先检验工作台入口和交付物清单，保留旧契约。
"""

import json
from pathlib import Path


def test_review_routes() -> None:
    service = json.loads(Path("apps/contracts/workbench.json").read_bytes())
    routes = {
        path: set(operations)
        for path, operations in service["paths"].items()
        if path.startswith("/api/projects/{")
    }
    for suffix, methods in (
        ("/reviews", {"get", "post"}),
        ("/waivers", {"post"}),
        ("/exports", {"post"}),
        ("/archives", {"post"}),
    ):
        [matches] = [value for name, value in routes.items() if name.endswith(suffix)]
        assert methods <= matches
    assert any("/exports/{" in path and "get" in routes[path] for path in routes)


def test_explicit_skills() -> None:
    script = Path("scripts/dev/build-app.sh").read_text()
    skills = {
        "tender-clause-extract",
        "gap-remediation-advisor",
        "deviation-table-draft",
        "outline-planner",
        "section-draft-writer",
        "consistency-and-placeholder-scan",
        "supervisor-review-brief",
    }
    for skill in skills:
        label = f"bidding-skills/{skill}/SKILL.md"
        assert script.count(label) == 1 and Path(label).read_bytes().strip()
