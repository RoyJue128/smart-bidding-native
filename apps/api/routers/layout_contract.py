# 排版契约脱敏样例。摘要仅展示格式，不能用作成品证明。
# 草稿通过受保护的二进制响应交付，无 JSON 正文或原件路径。
_ITEM = "/api/projects/{identifier}"


_READY = {
    "id": 1,
    "revision": 43,
    "package": "2",
    "states": ["confirmed", "confirmed", "confirmed", "confirmed", "in_progress", "locked"],
    "status": "ready",
    "job": None,
    "config": {
        "marginTop": "2.54",
        "fontLabel": "宋体",
        "lineHeight": "1.5",
        "showSealBox": True,
    },
    "suggestion": None,
    "font": {
        "selected": "宋体",
        "actual": "Noto Serif CJK SC",
        "substituted": True,
        "required": [],
        "message": "实际使用替代字体，请核对招标文件的字体要求。",
    },
    "pages": [
        {
            "number": 1,
            "area": "cover",
            "section": "",
            "asset": None,
            "revision": None,
            "sourcePage": None,
        },
        {
            "number": 2,
            "area": "body",
            "section": "r-d1-4",
            "asset": None,
            "revision": None,
            "sourcePage": None,
        },
        {
            "number": 3,
            "area": "attachment",
            "section": "r-d1-4",
            "asset": 5,
            "revision": 2,
            "sourcePage": 1,
        },
    ],
    "checks": [
        {"key": "a4", "passed": True},
        {"key": "styles", "passed": True},
        {"key": "seal", "passed": True},
        {"key": "toc", "passed": True},
        {"key": "templates", "passed": True},
        {"key": "pagination", "passed": True},
        {"key": "attachments", "passed": True},
        {"key": "watermark", "passed": True},
        {"key": "glyphs", "passed": True},
        {"key": "amounts", "passed": True},
        {"key": "pdfText", "passed": True},
        {"key": "config", "passed": True},
        {"key": "font", "passed": True},
        {"key": "content", "passed": True},
    ],
    "proof": {
        "proofId": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        "added": 0,
        "deleted": 0,
        "passed": True,
        "failures": [],
        "comparisons": [
            {
                "section": "r-d1-4",
                "kind": "paragraph",
                "row": 1,
                "column": 0,
                "before": "b" * 64,
                "after": "b" * 64,
                "added": 0,
                "deleted": 0,
            }
        ],
    },
}


def examples(png: str) -> dict[tuple[str, str], object]:
    """以通用小图占位生成业务契约的排版 JSON 样例。"""
    return {
        ("get", _ITEM + "/layouts"): _READY,
        ("post", _ITEM + "/layouts"): {"id": 1, "revision": 43, "job": 36},
        ("post", _ITEM + "/layout-suggestions/ignore"): {"id": 1, "revision": 42, "ignored": True},
        ("get", _ITEM + "/layout-previews"): {
            "id": 1,
            "revision": 43,
            "page": 1,
            "imageBase64": png,
        },
    }


def layout_descriptions(schemas: dict[str, dict[str, object]]) -> None:
    """为既有排版响应附加定位说明。结构异常时停止生成契约。"""
    schemas["Surface"]["description"] = (
        "整页缺失时无该页。实页附件未核实时保留 area=attachment，section 为空串，"
        "asset、revision、sourcePage 均为 null。附件检查失败时不开放附件页预览。"
    )
    props = schemas["ProofView"]["properties"]
    if not isinstance(props, dict):
        raise ValueError("排版证明字段缺失。")
    props["failures"].update(
        description=(
            "附件失败必有固定项 attachments。若能从授权冻结输入定位，另按原序追加 "
            "attachments:章节号:资料号:资料版本:源页；不能定位时只保留固定项。"
            "章节号为 [a-z0-9-]{1,64}。资料号和版本 1..9007199254740991，"
            "源页 1..2000 且在原件内，均无前导零。"
        ),
        examples=[["attachments", "attachments:r-d1-4:5:2:1"]],
    )
