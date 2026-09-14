# backend/app/api/sessions.py
"""会话接口：列表 / 保存 / 详情 / 删除。

全部按 user_id 做所有权隔离（IDOR 防护）。
"""
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.api.auth import client_ip
from app.config.settings import settings
from app.core.graph import delete_thread
from app.middleware.auth import verify_token
from app.models.responses import (
    SessionDeletedResponse,
    SessionDetail,
    SessionListResponse,
    SessionSavedResponse,
)
from app.services.behavior_service import behavior_service
from app.services.session_service import session_service

router = APIRouter(prefix="/api/sessions", tags=["sessions"])


class MessageItem(BaseModel):
    """会话消息出/入参结构。

    只强校验 role / content 两个真正被服务端依赖的字段；前端附加的 id /
    timestamp / references 通过 `extra="allow"` 原样保留 —— 它们会在「历史记录 →
    继续」时被前端回读使用，丢弃会导致恢复出的会话丢失引用与时间（P3-5）。
    """

    model_config = ConfigDict(extra="allow")

    role: Literal["user", "assistant"]
    content: str = Field(max_length=settings.max_message_chars)


class SessionSaveRequest(BaseModel):
    id: str = Field(min_length=1, max_length=64)
    title: str = Field(default="新对话", max_length=255)
    messages: list[MessageItem] = Field(default_factory=list)

    @field_validator("messages")
    @classmethod
    def _limit_messages(cls, value: list[MessageItem]) -> list[MessageItem]:
        """L14：前端每轮会把整包消息上报，长会话可达数 MB，需设上限。"""
        if len(value) > settings.max_session_messages:
            raise ValueError(
                f"单会话消息数不得超过 {settings.max_session_messages} 条"
            )
        return value


@router.get("", response_model=SessionListResponse)
async def list_sessions(payload: dict = Depends(verify_token)):
    """当前用户的会话列表：按调用方角色过滤 session_type（admin/user 分离）。"""
    return {
        "sessions": session_service.list_for_user(
            str(payload["sub"]), role=str(payload.get("role") or "user")
        )
    }


@router.post("", response_model=SessionSavedResponse)
async def save_session(req: SessionSaveRequest, payload: dict = Depends(verify_token)):
    try:
        session_service.save(
            req.id,
            str(payload["sub"]),
            req.title,
            # 经模型校验后回写为普通 dict（extra="allow" 会保留前端附加字段）
            [m.model_dump() for m in req.messages],
            role=str(payload.get("role") or "user"),
        )
    except ValueError as exc:
        # 会话 id 已被他人占用：必须回错误，否则前端会把保存失败当成功（P0-3）
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    return {"status": "saved", "id": req.id}


@router.get("/{session_id}", response_model=SessionDetail)
async def get_session(session_id: str, payload: dict = Depends(verify_token)):
    session = session_service.get(
        session_id, str(payload["sub"]), role=str(payload.get("role") or "user")
    )
    if session is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="会话不存在")
    return session


@router.delete("/{session_id}", response_model=SessionDeletedResponse)
async def delete_session(
    session_id: str, request: Request, payload: dict = Depends(verify_token)
):
    user_id = str(payload["sub"])
    if not session_service.delete(
        session_id, user_id, role=str(payload.get("role") or "user")
    ):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="会话不存在")

    # 会话记录删除后，同步清理其对话记忆（checkpointer thread），
    # 否则已删除的对话原文会永久留在 checkpoints.db 中（P2-6）
    memory_cleared = await delete_thread(session_id, user_id)

    behavior_service.log(
        user_id,
        "delete_session",
        {"session_id": session_id, "memory_cleared": memory_cleared},
        client_ip(request),
    )
    return {"status": "deleted", "id": session_id}
