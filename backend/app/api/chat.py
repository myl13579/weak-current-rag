# backend/app/api/chat.py
import json
from typing import Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sse_starlette.sse import EventSourceResponse
from app.core.orchestrator import orchestrator
from app.middleware.auth import verify_token
from app.config.settings import settings
from app.models.responses import ChatAnswerResponse

router = APIRouter(prefix="/api/chat", tags=["chat"])

# S8 修复：入参长度上限，避免超长 query 变成 LLM 成本/延迟 DoS
MAX_QUERY_CHARS = settings.max_query_chars
MAX_SESSION_ID_CHARS = 64

# 回答风格（persona）合法值 —— 注意与 JWT 里的权限 role(admin/user) 区分
Persona = Literal["user", "engineer", "designer", "manager"]


class ChatRequest(BaseModel):
    query: str = Field(min_length=1, max_length=MAX_QUERY_CHARS)
    role: Persona | None = None
    session_id: str | None = Field(default=None, max_length=MAX_SESSION_ID_CHARS)


@router.post("/ask", response_model=ChatAnswerResponse)
async def ask_question(req: ChatRequest, payload: dict = Depends(verify_token)):
    """非流式问答（需登录）。

    必须传 user_id：会话记忆的 thread_id 由「用户 + 会话」共同构成，
    否则可传他人 session_id 读写其对话记忆。
    """
    result = await orchestrator.answer(
        req.query,
        user_role=req.role,
        session_id=req.session_id,
        user_id=str(payload["sub"]),
    )
    return result


# 出参是 SSE 事件流（token* / done），无法用 Pydantic 模型描述；
# 显式声明介质类型，否则 /docs 会把它误标成 application/json 空 schema。
_SSE_RESPONSES = {
    200: {
        "description": "SSE 事件流：若干 `token` 事件后以一个 `done` 事件结束",
        "content": {"text/event-stream": {}},
    }
}


@router.get(
    "/stream",
    response_class=EventSourceResponse,
    responses=_SSE_RESPONSES,
)
async def stream_answer(
    query: str = Query(..., min_length=1, max_length=MAX_QUERY_CHARS),
    role: Persona | None = None,
    session_id: str | None = Query(default=None, max_length=MAX_SESSION_ID_CHARS),
    payload: dict = Depends(verify_token),
):
    """真正的 LLM 流式问答 SSE（需登录）"""

    async def event_generator():
        async for chunk in orchestrator.stream_answer(
            query,
            user_role=role,
            session_id=session_id,
            user_id=str(payload["sub"]),
        ):
            data = json.loads(chunk)
            if data["event"] == "token":
                yield {"event": "token", "data": json.dumps({"token": data["data"]})}
            elif data["event"] == "done":
                yield {"event": "done", "data": json.dumps({
                    "answer": data["answer"],
                    "references": data["references"],
                    "intent": data.get("intent"),
                    "from_web": data["from_web"],
                    "needs_clarification": data.get("needs_clarification", False),
                })}

    return EventSourceResponse(event_generator())
