"""Shared data structures and helpers for bid-workbench-v1 offline evals."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class EvalResult:
    """Single black-box or rule evaluation outcome."""

    case_id: str
    suite: str
    milestone: str
    title: str
    passed: bool
    evidence: str
    priority: str = "P0"
    is_regression: bool = False
    related_req: str = ""
    how_verified: str = ""
    expected: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def load_json(path: Path) -> dict[str, Any]:
    """Load UTF-8 JSON file as a dictionary."""
    with path.open("r", encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, dict):
        raise ValueError(f"Expected JSON object in {path}")
    return data


def read_text(path: Path) -> str:
    """Read UTF-8 text file."""
    return path.read_text(encoding="utf-8")
