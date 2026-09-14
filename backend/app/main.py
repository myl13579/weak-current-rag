import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.config.logging import install_logging_safety
from app.config.settings import settings
from app.api.admin import router as admin_router
from app.api.auth import router as auth_router
from app.api.chat import router as chat_router
from app.api.knowledge import router as knowledge_router
from app.api.sessions import router as sessions_router
from app.api.user import router as user_router
from app.api.ws import router as ws_router
from app.core.graph import close_checkpointer, init_checkpointer
from app.middleware.rate_limit import rate_limit_middleware
from app.models.responses import HealthResponse
from app.services.storage import db

logger = logging.getLogger(__name__)

# M5：抑制第三方库 DEBUG 日志 + 敏感信息脱敏（需在日志产生前安装）
install_logging_safety()


@asynccontextmanager
async def lifespan(app: FastAPI):
    """启动期初始化：建表 + checkpointer。

    二者都必须在事件循环内完成：旧实现把 checkpointer 初始化放在模块导入期并调用
    asyncio.run()，而 uvicorn 是在运行中的事件循环里导入应用的，导致必然失败。
    """
    try:
        db.ensure_tables()
    except Exception:  # noqa: BLE001
        logger.exception("数据库建表失败，请检查 DB_BACKEND 与连接配置")

    if not await init_checkpointer():
        logger.warning("checkpointer 不可用：多轮对话记忆失效，单轮问答不受影响")

    yield

    await close_checkpointer()


app = FastAPI(
    title=settings.app_name,
    version="0.1.0",
    description="弱电领域智能问答系统 API",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth_router)
app.include_router(user_router)
app.include_router(sessions_router)
app.include_router(admin_router)
app.include_router(chat_router)
app.include_router(knowledge_router)
app.include_router(ws_router)


@app.middleware("http")
async def security_headers(request, call_next):
    response = await call_next(request)
    # M6：补全安全头（HSTS 仅 HTTPS 生效，本地 HTTP 下被浏览器安全忽略）
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = (
        "camera=(), microphone=(), geolocation=(), payment=()"
    )
    response.headers["Strict-Transport-Security"] = (
        "max-age=31536000; includeSubDomains"
    )
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; connect-src 'self' ws: wss:"
    )
    return response


@app.middleware("http")
async def apply_rate_limit(request, call_next):
    """H4：敏感路径限流（需置于鉴权之前，独立于业务中间件）。"""
    return await rate_limit_middleware(request, call_next)


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    """M2：未处理异常兜底 —— 生产环境统一 500 不泄露内部细节。

    开发环境也仅返回异常类型名（不含堆栈与敏感信息），完整堆栈入服务端日志。
    """
    logger.exception("未处理异常 path=%s", request.url.path)
    if settings.is_production:
        detail = "服务器内部错误"
    else:
        detail = f"服务器内部错误（{type(exc).__name__}）"
    return JSONResponse(status_code=500, content={"detail": detail})


@app.get("/api/health", response_model=HealthResponse)
async def health_check():
    return {"status": "ok", "version": "0.1.0"}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app.main:app", host="0.0.0.0", port=8000, reload=True)
