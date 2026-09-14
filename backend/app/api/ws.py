# backend/app/api/ws.py
"""WebSocket 实时对话端点（M4）。

协议（详见 docs/ws-protocol.md）：
  客户端 -> 服务端：auth / message / cancel / ping
  服务端 -> 客户端：auth_ok / token / done / cancelled / error / warn / pong

错误帧分两级（代码审查 P2-9）：`error` 表示本轮/本连接已不可继续（认证失败、
空闲超时、生成失败）；`warn` 表示单条帧被拒但连接与当前回答不受影响（空 query、
未知帧类型、限流、上一轮未结束）。原实现统一用 `error`，前端只能一律当作致命
错误处理，会把已流式输出的正文覆盖成错误文案。

安全与健壮性：
- 认证走首帧 auth 帧（token 不入 URL，避免访问日志泄漏）；5s 未认证即断开
- 不使用 Cookie 鉴权，因此不存在跨站 WebSocket 劫持（CSWSH）
- 空闲 60s 自动断开；断线重连由客户端指数退避处理
"""
import asyncio
import json
import logging
from typing import Awaitable, Callable

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from jose import JWTError, jwt

from app.config.settings import settings
from app.core.graph import stream_answer
from app.middleware.rate_limit import allow_request

logger = logging.getLogger(__name__)

router = APIRouter(tags=["ws"])

AUTH_TIMEOUT_SECONDS = 5.0
IDLE_TIMEOUT_SECONDS = 60.0
MAX_QUERY_CHARS = settings.max_query_chars

SendFn = Callable[[dict], Awaitable[None]]


class ConnectionManager:
    """连接状态管理：维护 user_id -> WebSocket 集合。"""

    def __init__(self) -> None:
        self._connections: dict[str, set[WebSocket]] = {}

    async def register(self, user_id: str, websocket: WebSocket) -> None:
        self._connections.setdefault(user_id, set()).add(websocket)

    def unregister(self, user_id: str, websocket: WebSocket) -> None:
        conns = self._connections.get(user_id)
        if not conns:
            return
        conns.discard(websocket)
        if not conns:
            self._connections.pop(user_id, None)


manager = ConnectionManager()


def _decode_token(token: str) -> dict | None:
    try:
        return jwt.decode(
            token, settings.jwt_secret_key, algorithms=[settings.jwt_algorithm]
        )
    except JWTError:
        return None


async def _stream_answer(send: SendFn, frame: dict, user_id: str) -> None:
    """执行一轮问答，把 LangGraph 事件转换为 WS 帧。"""
    query = str(frame.get("query") or "").strip()
    # F20：会话多轮记忆 —— thread_id = user_id:session_id（按用户隔离，防越权读写）
    session_id = str(frame.get("session_id") or "") or None
    try:
        async for chunk in stream_answer(
            query,
            user_role=frame.get("role"),
            session_id=session_id,
            user_id=user_id,
        ):
            event = json.loads(chunk)
            if event.get("event") == "token":
                await send({"type": "token", "data": event["data"]})
            else:
                await send(
                    {
                        "type": "done",
                        "answer": event.get("answer", ""),
                        "references": event.get("references", []),
                        "intent": event.get("intent"),
                        "from_web": event.get("from_web", False),
                        "needs_clarification": event.get("needs_clarification", False),
                    }
                )
    except asyncio.CancelledError:
        await send({"type": "cancelled"})
        raise
    except Exception:  # noqa: BLE001
        # S3 修复：内部细节仅入日志，不回传异常文本给客户端
        logger.exception("WS 生成失败")
        await send({"type": "error", "message": "生成失败，请稍后重试"})


@router.websocket("/ws/chat")
async def chat_ws(websocket: WebSocket) -> None:
    await websocket.accept()

    send_lock = asyncio.Lock()

    async def send(payload: dict) -> None:
        async with send_lock:
            await websocket.send_json(payload)

    user: dict | None = None
    current: asyncio.Task | None = None

    try:
        # ---------- 首帧认证 ----------
        try:
            raw = await asyncio.wait_for(
                websocket.receive_text(), timeout=AUTH_TIMEOUT_SECONDS
            )
            first = json.loads(raw)
        except (asyncio.TimeoutError, json.JSONDecodeError):
            await send({"type": "error", "message": "认证超时或首帧非合法 JSON"})
            await websocket.close(code=4401)
            return

        if first.get("type") != "auth":
            await send({"type": "error", "message": "首帧必须为 auth"})
            await websocket.close(code=4401)
            return

        payload = _decode_token(str(first.get("token") or ""))
        if payload is None:
            await send({"type": "error", "message": "token 无效或已过期"})
            await websocket.close(code=4401)
            return

        user = payload
        user_id = str(payload.get("sub") or "")
        await manager.register(user_id, websocket)
        await send(
            {"type": "auth_ok", "user": user_id, "role": payload.get("role", "user")}
        )

        # ---------- 消息循环 ----------
        while True:
            try:
                raw = await asyncio.wait_for(
                    websocket.receive_text(), timeout=IDLE_TIMEOUT_SECONDS
                )
            except asyncio.TimeoutError:
                await send({"type": "error", "message": "空闲超时，连接关闭"})
                await websocket.close(code=4408)
                return

            try:
                frame = json.loads(raw)
            except json.JSONDecodeError:
                await send({"type": "warn", "message": "非法 JSON 帧"})
                continue

            ftype = frame.get("type")

            if ftype == "ping":
                await send({"type": "pong", "ts": frame.get("ts")})

            elif ftype == "cancel":
                if current and not current.done():
                    current.cancel()
                else:
                    await send({"type": "warn", "message": "当前无进行中的生成"})

            elif ftype == "message":
                query = str(frame.get("query") or "").strip()
                if not query:
                    await send({"type": "warn", "message": "query 不能为空"})
                    continue
                if len(query) > MAX_QUERY_CHARS:
                    await send(
                        {
                            "type": "warn",
                            "message": f"query 过长（上限 {MAX_QUERY_CHARS} 字符）",
                        }
                    )
                    continue
                if current and not current.done():
                    await send({"type": "warn", "message": "上一轮生成尚未结束"})
                    continue
                # S4 修复：WS 主链路不经过 HTTP 限流中间件，这里显式按用户限流
                allowed, retry_after = allow_request(f"user:{user_id}")
                if not allowed:
                    await send(
                        {"type": "warn", "message": f"请求过于频繁，请 {retry_after} 秒后重试"}
                    )
                    continue
                current = asyncio.create_task(_stream_answer(send, frame, user_id))

            else:
                await send({"type": "warn", "message": f"未知帧类型: {ftype}"})

    except WebSocketDisconnect:
        pass
    finally:
        if current and not current.done():
            current.cancel()
        if user is not None:
            manager.unregister(str(user.get("sub") or ""), websocket)
