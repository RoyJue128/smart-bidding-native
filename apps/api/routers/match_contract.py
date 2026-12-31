# 阶段二脱敏响应样例。金额以万元表示，百分比和分数保留定点字符串。
# 明示来源版本、有效的返回形状与人工处理，不引用任何真实文件。
_ITEM = "/api/projects/{identifier}"
MATCHES: dict[tuple[str, str], object] = {
    ("get", _ITEM + "/matches"): {
        "id": 1,
        "revision": 8,
        "ruleVersion": 0,
        "package": "2",
        "status": "ready",
        "job": 11,
        "states": ["confirmed", "in_progress", "locked", "locked", "locked", "locked"],
        "offer": {
            "rows": [
                {"itemName": "固定机场", "qty": "5.00", "unitPriceWan": "46.0000", "role": "whole"},
                {"itemName": "解体配件", "qty": "1.00", "unitPriceWan": "52.4400", "role": "part"},
            ],
            "parameters": [
                {"key": "powerW", "value": "750"},
                {"key": "windMs", "value": "11"},
                {"key": "shell", "value": "钢板"},
            ],
            "omittedWan": "0.00",
            "roundingAccepted": False,
        },
        "totals": {
            "subtotalsWan": ["230.00", "52.44"],
            "totalWan": "230.00",
            "partsWan": "52.44",
            "ratio": "1.14",
            "limitWan": "488.00",
            "roundingRequired": False,
        },
        "materials": [
            {
                "id": 21,
                "revision": 2,
                "purpose": "contract",
                "signedDate": "2024-06-18",
                "voltageKv": "110",
                "scope": "输电线路无人机巡检系统销售",
            },
            {
                "id": 22,
                "revision": 2,
                "purpose": "certificate",
                "signedDate": "",
                "voltageKv": "",
                "scope": "",
            },
        ],
        "findings": [
            {
                "id": "d1-2:CERTIFICATE",
                "anchorId": "d1-2",
                "group": "qualification",
                "rule": "CERTIFICATE",
                "risk": "red",
                "reason": "证书有效期早于投标截止日。",
                "missing": ["expiry"],
                "evidence": [{"kind": "asset", "id": 22, "revision": 2, "page": 1}],
                "candidates": [{"kind": "asset", "id": 23, "revision": 1, "page": 1}],
                "advice": "请复核证书有效期。",
            }
        ],
        "decisions": [
            {
                "finding": "d1-2:CERTIFICATE",
                "action": "deferred",
                "reason": "等待更新证明后在终审复核",
                "source": None,
                "reviewStage": 6,
            }
        ],
        "performanceScore": "0.00",
        "deduction": "0.00",
    },
    ("post", _ITEM + "/match-recalculations"): {"id": 1, "revision": 9, "job": 12},
    ("post", _ITEM + "/price-imports"): {
        "revision": 8,
        "ruleVersion": 0,
        "offer": {
            "rows": [
                {"itemName": "固定机场", "qty": "5.00", "unitPriceWan": "46.0000", "role": "whole"},
                {"itemName": "解体配件", "qty": "1.00", "unitPriceWan": "52.4400", "role": "part"},
            ],
            "parameters": [
                {"key": "powerW", "value": "750"},
                {"key": "windMs", "value": "11"},
                {"key": "shell", "value": "钢板"},
            ],
            "omittedWan": "0.00",
            "roundingAccepted": False,
        },
        "totals": {
            "subtotalsWan": ["230.00", "52.44"],
            "totalWan": "230.00",
            "partsWan": "52.44",
            "ratio": "1.14",
            "limitWan": "488.00",
            "roundingRequired": False,
        },
        "previewHash": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
    },
    ("put", _ITEM + "/prices"): {
        "id": 1,
        "revision": 9,
        "totals": {
            "subtotalsWan": ["230.00", "52.44"],
            "totalWan": "230.00",
            "partsWan": "52.44",
            "ratio": "1.14",
            "limitWan": "488.00",
            "roundingRequired": False,
        },
    },
    ("post", _ITEM + "/price-trials"): {
        "benchmarkWan": "472.000000",
        "deviationPct": "-51.27",
        "score": "45.00",
        "hypothetical": True,
    },
    ("post", _ITEM + "/decisions"): {"id": 1, "revision": 9, "risk": "red", "reviewStage": 6},
}
