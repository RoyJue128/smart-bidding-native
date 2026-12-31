# 本机工作台的业务路由集中注册，保持既有匹配顺序。
# 仅生成受认证的业务契约，不装配其他应用或引入存储依赖。
from fastapi import FastAPI


def register(application: FastAPI) -> None:
    """装载固定路由并生成文档，缺少必需样例时拒绝启动。"""
    from apps.api.routers import (
        addenda,
        assets,
        contract,
        exports,
        history,
        jobs,
        layouts,
        matches,
        outlines,
        prices,
        projects,
        reviews,
        sections,
        sessions,
        settings,
        shell,
        tenders,
    )

    for module in (
        sessions,
        projects,
        settings,
        jobs,
        layouts,
        reviews,
        exports,
        shell,
        assets,
        history,
        tenders,
        addenda,
        matches,
        outlines,
        sections,
        prices,
    ):
        application.include_router(module.router)
    contract.describe(application)
