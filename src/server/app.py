"""FastAPI 应用入口：仅监听 127.0.0.1，统一错误信封，启动契约自检。"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .config import get_settings
from .db import Repository, get_database
from .domain.errors import WorkbenchError
from .gateway.runner import get_gateway
from .routers import ai, attention, commit, editing, exchange, release, system, workspaces
from . import __version__

logger = logging.getLogger("workbench")


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    settings.ensure_runtime_dirs()
    try:
        database = get_database()
        database.initialize()
        from .util import today

        stamp = today().replace("-", "")
        existing = list(settings.backup_dir.glob("workbench-" + stamp + "*.db")) if settings.backup_dir.exists() else []
        if not existing:
            database.backup(settings.backup_dir, keep=settings.backup_keep)
            logger.info("已生成当日数据库备份")
    except Exception as exc:  # noqa: BLE001
        logger.warning("数据库初始化/备份失败：%s", exc)
    # WBS 3.13：启动时核对审计哈希链与 JSONL 镜像；只告警，不阻断启动。
    try:
        repo = Repository(get_database())
        chain = repo.verify_audit_chain()
        mirror = repo.verify_audit_mirror()
        if not chain["ok"]:
            logger.warning("审计哈希链断裂：%s", chain.get("first_break"))
        if not mirror["ok"]:
            logger.warning("审计 JSONL 镜像不一致：%s", mirror.get("first_issue"))
    except Exception as exc:  # noqa: BLE001
        logger.warning("审计完整性检查失败：%s", exc)
    status = get_gateway().doctor(force=True)
    logger.info("引擎状态：available=%s version=%s readonly=%s reason=%s",
                status.available, status.version, status.readonly, status.reason)
    try:
        from .services.jobs import get_job_service

        get_job_service().recover_on_startup()
    except Exception as exc:  # noqa: BLE001
        logger.warning("作业恢复失败：%s", exc)
    yield


def create_app() -> FastAPI:
    app = FastAPI(title="网页版中英对照翻译编辑工作台", version=__version__,
                  lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://127.0.0.1:5173", "http://localhost:5173",
                       "http://127.0.0.1:8787", "http://localhost:8787"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["Content-Range", "Accept-Ranges", "ETag"],
    )

    @app.exception_handler(WorkbenchError)
    async def handle_workbench_error(_: Request, exc: WorkbenchError):
        return JSONResponse(status_code=exc.status_code, content=exc.envelope())

    @app.exception_handler(RequestValidationError)
    async def handle_validation(_: Request, exc: RequestValidationError):
        return JSONResponse(status_code=422, content={
            "error": {"code": "VALIDATION_ERROR", "message": "请求参数不合法",
                      "details": exc.errors()},
        })

    @app.exception_handler(Exception)
    async def handle_unexpected(_: Request, exc: Exception):
        logger.exception("未预期异常")
        return JSONResponse(status_code=500, content={
            "error": {"code": "INTERNAL_ERROR", "message": "服务器内部错误，请查看运行日志"},
        })

    api = "/api/v1"
    app.include_router(system.router, prefix=api)
    app.include_router(workspaces.router, prefix=api)
    app.include_router(editing.router, prefix=api)
    app.include_router(commit.router, prefix=api)
    app.include_router(release.router, prefix=api)
    app.include_router(ai.router, prefix=api)
    app.include_router(exchange.router, prefix=api)
    app.include_router(attention.router, prefix=api)

    dist = Path(__file__).resolve().parents[1] / "web" / "dist"
    if dist.exists():
        assets = dist / "assets"
        if assets.exists():
            app.mount("/assets", StaticFiles(directory=assets), name="assets")

        @app.get("/{full_path:path}", include_in_schema=False)
        async def spa(full_path: str):
            if full_path.startswith("api/"):
                return JSONResponse(status_code=404, content={
                    "error": {"code": "NOT_FOUND", "message": "接口不存在"}})
            candidate = (dist / full_path).resolve()
            try:
                candidate.relative_to(dist.resolve())
            except ValueError:
                return JSONResponse(status_code=404, content={
                    "error": {"code": "NOT_FOUND", "message": "资源不存在"}})
            if full_path and candidate.is_file():
                return FileResponse(candidate)
            return FileResponse(dist / "index.html")
    return app



app = create_app()
