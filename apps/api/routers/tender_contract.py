# 为独立工作台契约提供招标阶段成功响应，全部使用合成的演示编号和内容。
# 样例不读取项目、不嵌入原件，单页 PNG 由工作台统一提供。
_ITEM = "/api/projects/{identifier}"
_BOX = {"x0": 0.1, "y0": 0.2, "x1": 0.9, "y1": 0.3}
_ROW = {
    "id": "d1-1",
    "anchorId": "d1-1",
    "document": 1,
    "chapter": "第一章",
    "number": "2.5",
    "page": 3,
    "bbox": _BOX,
    "uncertain": False,
    "package": "2",
    "table": "redlines",
    "section": "sec-02",
    "confidence": "80.00",
    "risk": "red",
    "critical": True,
    "star": True,
    "source": "rule",
    "text": "★最高投标限价 165.00 万元",
    "original": "★最高投标限价 165.00 万元",
    "confirmed": False,
    "template": "",
    "fields": [],
}
_READY = {
    "id": 1,
    "revision": 2,
    "status": "ready",
    "job": 12,
    "packages": [{"ref": "1", "name": "标包 1"}, {"ref": "2", "name": "标包 2"}],
    "package": "2",
    "tenderCode": "DEMO-01",
    "maxBidLimitWan": "165.00",
    "states": ["not_started", *(["locked"] * 5)],
    "tables": {
        "metadata": [],
        "redlines": [_ROW],
        "scoring": [],
        "qualification": [],
        "supply": [],
        "templates": [],
    },
    "changes": [],
}


def examples(png: str) -> dict[tuple[str, str], object]:
    """输入合成 PNG 的 Base64，返回按方法、路由索引的脱敏样例，不访问业务数据。"""
    return {
        ("get", _ITEM + "/tables"): _READY,
        ("get", _ITEM + "/previews"): {
            "anchorId": "d1-1",
            "revision": 2,
            "page": 3,
            "bbox": _BOX,
            "imageBase64": png,
        },
        ("post", _ITEM + "/tender-documents"): {"id": 1, "revision": 2, "job": 11},
        ("post", _ITEM + "/packages"): {"id": 1, "revision": 2, "job": 12},
        ("post", _ITEM + "/clause-confirmations"): {
            "id": 1,
            "revision": 3,
            "accepted": 1,
            "skipped": 0,
        },
        ("post", _ITEM + "/stages/{number}/confirmations"): {"id": 1, "revision": 4, "stage": 2},
        ("post", _ITEM + "/addenda"): {"id": 1, "revision": 5, "job": 13},
        ("post", _ITEM + "/addendum-resolutions"): {"id": 1, "revision": 6},
    }
