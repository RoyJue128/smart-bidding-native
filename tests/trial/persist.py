"""独立持久实例按手册实测，含运行中账号维护拒绝和旧会话撤销。
两次启动均显式清空模型配置，不读默认实例、已有试用目录或用户口令。
"""

import re
from uuid import UUID

from tests.m1.scenarios import CURRENT, MODE, RECORDS
from tests.m2.wire import denied
from tests.m7.wire import Page
from tests.trial.artifacts import archive, publish, restored
from tests.trial.controls import MODEL, offline
from tests.trial.instance import Instance, active, enroll, fresh, session, sign
from tests.trial.journey import author, matching, scan, typeset
from tests.trial.screens import browser
from tests.trial.test_configuration import FLASH, PRO


def _submitted(instance: Instance, final: Page) -> UUID:
    """匿名管道回传的浏览器下载摘要须逐项匹配发布快照，回执由正式接口重放核对。"""
    assert final.snapshot
    result = browser("published", instance.origin, instance.owner, final.id, final.snapshot)
    assert result
    folder, published, archive_step, receipt = result.decode().splitlines()
    assert re.fullmatch(r"apps/web/build/trial-screen-[a-zA-Z0-9]+", folder)
    assert published == "通过 published 4 档 × 2 桌面缩放"
    assert archive_step == "通过 archive 4 档 × 2 桌面缩放"
    word, pdf, request = receipt.split()
    assert {"docx": word, "pdf": pdf} == {item.format: item.digest for item in final.files}
    print("定稿与归档实服截图", folder, flush=True)
    print(published, archive_step, "双格式实点下载摘要一致", flush=True)
    return UUID(request)


def persistent() -> None:
    """先建号，核对六阶段和独立已投归档，再重启、拒绝旧 Cookie、登录复读。"""
    instance = fresh()
    enroll(instance)
    with session(instance) as client:
        with active(instance):
            sign(client, instance.owner)
            assert client.get(MODEL).json() == {"revision": 0, "model": FLASH, "source": "server"}
            browser("settings", instance.origin, instance.owner, 0)
            chosen = client.get(MODEL).json()
            assert chosen["model"] == PRO and chosen["source"] == "organization"
            with session(instance) as peer:
                sign(peer, instance.peer)
                assert peer.get(MODEL).json() == chosen
            match = matching(client)
            book, _ = author(client, match)
            page = scan(client, typeset(client, book))
            offline(client, page)
            final = publish(client, page)
            expected = archive(client, final, _submitted(instance, final))
            mode = client.get(MODE).json()
            assert not mode["connected"]
            print("已投归档与双格式原件核验通过", flush=True)
        with active(instance):
            denied(client.get(CURRENT), 401, "UNAUTHENTICATED")
            sign(client, instance.owner)
            assert client.get(MODEL).json() == chosen and client.get(MODE).json() == mode
            browser("restart", instance.origin, instance.owner, expected.receipt.id)
            restored(client, expected)
            assert client.get(RECORDS, params={"kind": "outbound", "days": 30}).json() == []
    print("重启后组织型号、历史、私桶与原件一致，旧会话拒绝，实例已停机", flush=True)
