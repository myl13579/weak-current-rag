# backend/app/api/chat.py
import json
from fastapi import APIRouter
from pydantic import BaseModel
from sse_starlette.sse import EventSourceResponse
from app.core.orchestrator import orchestrator

router = APIRouter(prefix="/api/chat", tags=["chat"])


class ChatRequest(BaseModel):
    query: str
    role: str | None = None
    session_id: str | None = None


@router.post("/ask")
async def ask_question(req: ChatRequest):
    """非流式问答"""
    result = await orchestrator.answer(
        req.query, user_role=req.role, session_id=req.session_id
    )
    return result


@router.get("/stream")
async def stream_answer(query: str, role: str | None = None, session_id: str | None = None):
    """真正的 LLM 流式问答 SSE"""

    async def event_generator():
        async for chunk in orchestrator.stream_answer(
            query, user_role=role, session_id=session_id
        ):
            data = json.loads(chunk)
            if data["event"] == "token":
                yield {"event": "token", "data": json.dumps({"token": data["data"]})}
            elif data["event"] == "done":
                yield {"event": "done", "data": json.dumps({
                    "answer": data["answer"],
                    "references": data["references"],
                    "from_web": data["from_web"],
                    "needs_clarification": data.get("needs_clarification", False),
                })}

    return EventSourceResponse(event_generator())
