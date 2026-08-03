import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from app import __version__
from app.config import get_settings
from app.database import init_db
from app.logging_config import setup_logging
from app.middleware import RequestLoggingMiddleware
from app.routers import admin, achievements, auth, chat, health, sessions
from app.services.prompt import load_persona_text

logger = logging.getLogger(__name__)

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    setup_logging(settings.log_level)
    init_db()
    persona_len = len(load_persona_text())
    logger.info("Database initialized")
    logger.info(
        "AI镜像聊天助手 ready version=%s model=%s persona_chars=%d",
        __version__,
        settings.llm_model,
        persona_len,
    )
    if not settings.llm_configured:
        logger.warning("LLM_API_KEY 未配置，聊天将返回兜底回复")
    from app.services.data_backup import start_backup_scheduler, stop_backup_scheduler

    start_backup_scheduler()
    try:
        yield
    finally:
        stop_backup_scheduler()
        logger.info("data backup scheduler stopped")

def _validation_detail_zh(errors: list) -> str:
    field_names = {
        "password": "密码",
        "username": "昵称",
        "current_password": "当前密码",
        "new_password": "新密码",
        "content": "内容",
        "message": "消息",
        "invite_code": "邀请码",
        "note": "说明",
    }
    parts: list[str] = []
    for err in errors:
        loc = [str(x) for x in err.get("loc", ()) if x not in ("body", "query", "path")]
        field_key = loc[-1] if loc else ""
        field = field_names.get(field_key, field_key)
        typ = err.get("type") or ""
        ctx = err.get("ctx") or {}
        if typ == "string_too_short":
            n = ctx.get("min_length")
            if field_key == "password" or field == "密码":
                parts.append(f"密码至少需要 {n} 个字符" if n else "密码太短")
            elif field:
                parts.append(f"{field}至少需要 {n} 个字符" if n else f"{field}太短")
            else:
                parts.append(f"内容至少需要 {n} 个字符" if n else "内容太短")
            continue
        if typ == "string_too_long":
            n = ctx.get("max_length")
            if field:
                parts.append(f"{field}最多 {n} 个字符" if n else f"{field}过长")
            else:
                parts.append("内容过长")
            continue
        if typ == "missing":
            parts.append(f"请填写{field}" if field else "请填写必填项")
            continue
        msg = str(err.get("msg") or "").strip()
        if msg and field:
            parts.append(f"{field}：{msg}")
        elif msg:
            parts.append(msg)
        elif field:
            parts.append(f"{field}填写有误")
    return "；".join(parts) if parts else "填写有误，请检查后重试"


def create_app() -> FastAPI:
    app = FastAPI(
        title="AI镜像聊天助手",
        description="人格镜像聊天助手（DeepSeek V4 Flash）",
        version=__version__,
        lifespan=lifespan,
    )
    app.add_middleware(RequestLoggingMiddleware)

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(
        _request: Request, exc: RequestValidationError
    ):
        return JSONResponse(
            status_code=422,
            content={"detail": _validation_detail_zh(list(exc.errors()))},
        )

    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(achievements.router)
    app.include_router(admin.router)
    app.include_router(sessions.router)
    app.include_router(chat.router)

    if STATIC_DIR.is_dir():
        html_headers = {
            "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
            "Pragma": "no-cache",
            "Expires": "0",
        }

        # 页面路由须注册在 StaticFiles mount 之前，否则部分环境下会 404
        @app.get("/", include_in_schema=False)
        def chat_page():
            """朋友聊天页。"""
            return FileResponse(
                STATIC_DIR / "chat.html",
                media_type="text/html; charset=utf-8",
                headers=html_headers,
            )

        @app.get("/admin", include_in_schema=False)
        def admin_page():
            """主人管理台：健康检查 + 会话记录。"""
            return FileResponse(
                STATIC_DIR / "admin.html",
                media_type="text/html; charset=utf-8",
                headers=html_headers,
            )

        @app.get("/sessions", include_in_schema=False)
        def sessions_page():
            """兼容旧链接，跳转到管理台。"""
            return RedirectResponse(url="/admin")

        # 旧书签 /static/*.html 同样禁缓存，避免仍吃到关服前的旧 SPA
        @app.get("/static/admin.html", include_in_schema=False)
        def admin_static_page():
            return FileResponse(
                STATIC_DIR / "admin.html",
                media_type="text/html; charset=utf-8",
                headers=html_headers,
            )

        @app.get("/static/chat.html", include_in_schema=False)
        def chat_static_page():
            return FileResponse(
                STATIC_DIR / "chat.html",
                media_type="text/html; charset=utf-8",
                headers=html_headers,
            )

        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    return app


app = create_app()
