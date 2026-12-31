# 组织选模与项目问答的脱敏契约样例。
# 仅演示业务参数，不接收配置地址、凭据或文件上下文。
from apps.api.routers.review_contract import REQUESTS

CHAT = "/api/projects/{identifier}" + "/assistant-messages"
_MODEL = "/api/settings/ai-model"
WRITES = {
    **REQUESTS,
    CHAT: {
        "requestId": "a453c7f7-04cc-44d4-a022-aabb27c79775",
        "revision": 7,
        "stage": 1,
        "message": "需要核对哪些条款？",
    },
    _MODEL: {
        "requestId": "c8cc1ea5-d430-46f6-94fd-d552eef48cba",
        "revision": 2,
        "model": "deepseek-v4-pro",
    },
}
EXAMPLES: dict[tuple[str, str], object] = {
    ("post", CHAT): {
        "id": 1,
        "revision": 7,
        "stage": 1,
        "mode": "online",
        "label": "AI 建议，请以原文和规则校验为准",
        "answer": "请先核对已标注的资格要求。",
        "sources": [{"ref": "s1", "anchorId": "d2-19", "page": 2, "table": "qualification"}],
    },
    ("get", _MODEL): {"revision": 2, "model": "deepseek-flash", "source": "server"},
    ("put", _MODEL): {"revision": 3},
}
