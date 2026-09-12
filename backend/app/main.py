from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.config.settings import settings
from app.api.admin import router as admin_router
from app.api.auth import router as auth_router
from app.api.chat import router as chat_router
from app.api.knowledge import router as knowledge_router
from app.api.sessions import router as sessions_router
from app.api.user import router as user_router
from app.api.ws import router as ws_router
from app.middleware.rate_limit import rate_limit_middleware

app = FastAPI(
    title=settings.app_name,
    version="0.1.0",
    description="弱电领域智能问答系统 API",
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
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; connect-src 'self' ws: wss:"
    )
    return response


@app.middleware("http")
async def apply_rate_limit(request, call_next):
    """H4：敏感路径限流（需置于鉴权之前，独立于业务中间件）。"""
    return await rate_limit_middleware(request, call_next)


@app.get("/api/health")
async def health_check():
    return {"status": "ok", "version": "0.1.0"}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app.main:app", host="0.0.0.0", port=8000, reload=True)
