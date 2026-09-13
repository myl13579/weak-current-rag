# backend/app/core/orchestrator.py
"""兼容门面 —— 对外接口保持不变，内部委托给 LangGraph 编排图。

保留此模块是为了让 api/chat.py 等调用方零改动；
真正的编排逻辑见 app/core/graph.py。
"""
from typing import AsyncIterator

from app.core.graph import answer as _graph_answer
from app.core.graph import stream_answer as _graph_stream_answer


class Orchestrator:
    """门面类：把旧接口转发到 LangGraph。"""

    async def answer(
        self,
        query: str,
        user_role: str | None = None,
        session_id: str | None = None,
        user_id: str | None = None,
    ) -> dict:
        return await _graph_answer(query, user_role, session_id, user_id)

    async def stream_answer(
        self,
        query: str,
        user_role: str | None = None,
        session_id: str | None = None,
        user_id: str | None = None,
    ) -> AsyncIterator[str]:
        async for chunk in _graph_stream_answer(query, user_role, session_id, user_id):
            yield chunk


orchestrator = Orchestrator()
