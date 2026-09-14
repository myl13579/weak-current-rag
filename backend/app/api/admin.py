# backend/app/api/admin.py
"""管理员接口：用户信息 / 行为监控 / 提示词管理 / 对话查看与摘要。

授权集中在 router 级依赖 `require_role("admin")`，不散落到各处理函数。
个人资料、会话等用户侧接口不在此模块。
"""
from fastapi import APIRouter, Depends, HTTPException, Request, status
from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate
from pydantic import BaseModel, Field

import logging

from app.api.auth import client_ip
from app.middleware.auth import require_role
from app.models.responses import (
    AdminConversationDetail,
    AdminConversationListResponse,
    AdminUserListResponse,
    BehaviorLogListResponse,
    ConversationSummaryResponse,
    PromptHistoryResponse,
    PromptInfo,
    PromptListResponse,
)
from app.services.behavior_service import behavior_service
from app.services.llm_factory import get_chat_model, is_llm_configured
from app.services.prompt_service import prompt_service
from app.services.session_service import session_service
from app.services.user_service import user_service

logger = logging.getLogger(__name__)

# 复用同一个依赖可调用对象，FastAPI 会缓存结果，避免重复校验
_admin = require_role("admin")

router = APIRouter(
    prefix="/api/admin",
    tags=["admin"],
    dependencies=[Depends(_admin)],
)


class PromptUpdate(BaseModel):
    # 上限防止把超大文本写进提示词表（原实现只有 min_length，无上限）
    content: str = Field(min_length=1, max_length=20000)


class PromptRollback(BaseModel):
    version: int = Field(ge=1)


# --------------------------- 用户信息 ---------------------------


@router.get("/users", response_model=AdminUserListResponse)
async def list_users():
    return {"users": user_service.list_users()}


# --------------------------- 行为监控 ---------------------------


@router.get("/behavior-logs", response_model=BehaviorLogListResponse)
async def list_behavior_logs(limit: int = 100, user_id: str | None = None):
    """行为日志。仅含行为元数据，不含对话原文。"""
    return {"logs": behavior_service.recent(limit=min(limit, 500), user_id=user_id)}


# --------------------------- 提示词管理 ---------------------------


@router.get("/prompts", response_model=PromptListResponse)
async def list_prompts():
    return {"prompts": prompt_service.get_all()}


@router.put("/prompts/{key}", response_model=PromptInfo)
async def update_prompt(
    key: str, req: PromptUpdate, request: Request, payload: dict = Depends(_admin)
):
    try:
        result = prompt_service.update(key, req.content, str(payload.get("sub") or ""))
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    behavior_service.log(
        str(payload.get("sub") or ""),
        "update_prompt",
        {"key": key, "version": (result or {}).get("version")},
        client_ip(request),
    )
    return result


@router.get("/prompts/{key}/history", response_model=PromptHistoryResponse)
async def prompt_history(key: str, limit: int = 20):
    return {"history": prompt_service.history(key, limit=min(limit, 100))}


@router.post("/prompts/{key}/rollback", response_model=PromptInfo)
async def rollback_prompt(
    key: str, req: PromptRollback, request: Request, payload: dict = Depends(_admin)
):
    try:
        result = prompt_service.rollback(
            key, req.version, str(payload.get("sub") or "")
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    behavior_service.log(
        str(payload.get("sub") or ""),
        "rollback_prompt",
        {"key": key, "from_version": req.version, "version": (result or {}).get("version")},
        client_ip(request),
    )
    return result


@router.post("/prompts/{key}/reset", response_model=PromptInfo)
async def reset_prompt(
    key: str, request: Request, payload: dict = Depends(_admin)
):
    try:
        result = prompt_service.reset(key)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    behavior_service.log(
        str(payload.get("sub") or ""),
        "reset_prompt",
        {"key": key},
        client_ip(request),
    )
    return result


# --------------------------- 对话查看与摘要 ---------------------------


@router.get("/conversations", response_model=AdminConversationListResponse)
async def list_conversations(limit: int = 100, user_id: str | None = None):
    return {
        "conversations": session_service.list_all(
            limit=min(limit, 500), user_id=user_id
        )
    }


@router.get("/conversations/{session_id}", response_model=AdminConversationDetail)
async def get_conversation(session_id: str):
    session = session_service.get_any(session_id)
    if session is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="会话不存在"
        )
    return session


@router.post("/conversations/{session_id}/summary", response_model=ConversationSummaryResponse)
async def summarize_conversation(
    session_id: str, request: Request, payload: dict = Depends(_admin)
):
    """用 LLM 生成会话摘要。

    按安全设计（8.2）：摘要只读返回，不落库，避免在审计侧堆积对话原文。
    """
    session = session_service.get_any(session_id)
    if session is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="会话不存在"
        )

    messages = session.get("messages") or []
    if not messages:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="会话为空")

    conversation = "\n".join(
        f"{m.get('role', 'unknown')}: {str(m.get('content', ''))[:1000]}"
        for m in messages[:40]
    )

    if not is_llm_configured():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="未配置 LLM API Key，无法生成摘要",
        )

    try:
        prompt = ChatPromptTemplate.from_messages(
            [
                ("system", prompt_service.get("summarizer")),
                ("user", "对话内容如下：\n\n{conversation}"),
            ]
        )
        chain = prompt | get_chat_model(temperature=0.2) | StrOutputParser()
        summary = await chain.ainvoke({"conversation": conversation})
    except Exception as exc:  # noqa: BLE001
        # 不向客户端暴露堆栈；仅记录日志，返回可读的上游错误
        logger.warning("摘要生成失败 session=%s", session_id, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"LLM 调用失败，无法生成摘要（{type(exc).__name__}）",
        )

    behavior_service.log(
        str(payload.get("sub") or ""),
        "summarize_conversation",
        {"session_id": session_id},
        client_ip(request),
    )
    return {"session_id": session_id, "summary": summary}
