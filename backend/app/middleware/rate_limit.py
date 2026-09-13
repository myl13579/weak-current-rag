# backend/app/middleware/rate_limit.py
"""内存滑动窗口限流（H4 修复）。

零依赖：不引入 Redis，进程内用 deque 记录时间戳，惰性清理过期项。
适用单实例部署；多实例/多进程需替换为共享存储（如 Redis）。

维度策略：
- 可识别登录用户 → 按 `user:<sub>` 限流
- 匿名 / 无法识别 → 按 `ip:<client_ip>` 限流
既防单用户刷 LLM 成本，也防单 IP 匿名滥用。
"""
import threading
import time
from collections import defaultdict, deque

from fastapi import Request
from starlette.responses import JSONResponse

from app.config.settings import settings

# 敏感路径前缀：LLM 成本 / 写操作 / 认证爆破面
_RATE_LIMITED_PREFIXES = (
    "/api/chat",
    "/api/knowledge/upload",
    "/api/knowledge/delete",
    "/api/auth/login",
    "/api/auth/register",
)


class SlidingWindowLimiter:
    """线程安全的固定窗口大小滑动限流器。"""

    def __init__(self, max_requests: int, window_seconds: float) -> None:
        self.max_requests = max_requests
        self.window = window_seconds
        self._hits: dict[str, deque] = defaultdict(deque)
        self._lock = threading.Lock()

    def allow(self, key: str) -> tuple[bool, int]:
        """返回 (是否放行, retry_after 秒)。"""
        now = time.monotonic()
        with self._lock:
            q = self._hits[key]
            # 惰性清理窗口外的时间戳
            while q and now - q[0] >= self.window:
                q.popleft()
            if len(q) < self.max_requests:
                q.append(now)
                return True, 0
            retry_after = self.window - (now - q[0])
            return False, max(1, int(retry_after))


_limiter = SlidingWindowLimiter(
    max_requests=settings.rate_limit_requests,
    window_seconds=settings.rate_limit_window_seconds,
)


def allow_request(key: str) -> tuple[bool, int]:
    """供非 HTTP 入口复用同一限流器（如 WebSocket 消息帧）。

    HTTP 中间件只覆盖 /api/* 前缀，WS 主链路不会经过它，
    因此 WS 侧必须显式调用本函数，否则登录用户可无限刷 LLM。
    """
    if not settings.rate_limit_enabled:
        return True, 0
    return _limiter.allow(key)


def _extract_sub(request: Request) -> str | None:
    """尽力从 Authorization Bearer token 提取 sub（识别登录用户），失败返回 None。"""
    header = request.headers.get("authorization", "")
    if not header.lower().startswith("bearer "):
        return None
    token = header[7:].strip()
    if not token:
        return None
    try:
        from jose import jwt as _jwt

        payload = _jwt.decode(
            token, settings.jwt_secret_key, algorithms=[settings.jwt_algorithm]
        )
        return payload.get("sub") or None
    except Exception:  # noqa: BLE001
        # 非法/过期 token 不在限流层处理，交给后续鉴权依赖返回 401
        return None


async def rate_limit_middleware(request: Request, call_next):
    """对敏感路径按用户/IP 滑动窗口限流，超限返回 429。"""
    if not settings.rate_limit_enabled:
        return await call_next(request)

    path = request.url.path
    if not path.startswith(_RATE_LIMITED_PREFIXES):
        return await call_next(request)

    sub = _extract_sub(request)
    client_ip = request.client.host if request.client else "unknown"
    key = f"user:{sub}" if sub else f"ip:{client_ip}"

    allowed, retry_after = _limiter.allow(key)
    if not allowed:
        return JSONResponse(
            status_code=429,
            content={"detail": "请求过于频繁，请稍后再试"},
            headers={"Retry-After": str(retry_after)},
        )
    return await call_next(request)
