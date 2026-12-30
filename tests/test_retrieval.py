# 离线约束与检索前置条件。模型功能实测由本地入口另行调用。
# 不联网拉取或改动已有缓存。
from pathlib import Path

import pytest

from apps.api.clients.embeddings import LocalEmbeddings
from apps.api.domain.errors import BusinessError
from apps.api.repositories.vectors import _vector


def test_no_model_no_fallback(tmp_path: Path) -> None:
    with pytest.raises(BusinessError, match="SERVICE_UNAVAILABLE"):
        LocalEmbeddings(tmp_path).embed("资格证明")


def test_wrong_snapshot_rejected(tmp_path: Path) -> None:
    (tmp_path / "config.json").write_text("{}")
    with pytest.raises(BusinessError, match="SERVICE_UNAVAILABLE"):
        LocalEmbeddings(tmp_path).embed("合成资料")


@pytest.mark.parametrize("size", [0, 1535, 1537])
def test_dimension(size: int) -> None:
    with pytest.raises(BusinessError, match="INVALID_REQUEST"):
        _vector((1.0,) * size)


@pytest.mark.parametrize("value", [float("nan"), float("inf"), 0.0, True])
def test_numerical_limits(value: float) -> None:
    with pytest.raises(BusinessError, match="INVALID_REQUEST"):
        _vector((value,) * 1536)


@pytest.mark.parametrize("size", [0, 16385])
def test_empty_or_excess_text(tmp_path: Path, size: int) -> None:
    with pytest.raises(BusinessError, match="INVALID_REQUEST"):
        LocalEmbeddings(tmp_path).embed("字" * size)
