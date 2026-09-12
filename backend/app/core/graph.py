# backend/app/core/graph.py
"""LangGraph 编排图 —— 替代原手写串行 orchestrator。

图结构（对应七阶段 pipeline）：
    START → classify ─(confidence<0.3)→ clarify → END
                   └──→ route → retrieve ─(needs_web)→ web_fallback → generate → END
                                        └────────────→ generate → END

F20 对话记忆：通过 `AsyncSqliteSaver` checkpointer + `messages` 的 `add_messages`
reducer 实现多轮上下文累积。同一 `thread_id`（= session_id）的多次调用会自动
追加历史消息，生成节点据此获得多轮上下文；状态持久化到 SQLite 文件，零外部服务。
"""
import asyncio
import json
import logging
from pathlib import Path
from typing import AsyncIterator

from langchain_core.messages import AIMessageChunk, HumanMessage
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.graph import END, START, StateGraph

from app.config.settings import settings
from app.core import nodes
from app.core.state import GraphState

logger = logging.getLogger(__name__)

# 进入图状态的自定义 Pydantic 模型，需注册到 checkpointer 的 msgpack 白名单，
# 否则反序列化时告警，且未来版本会阻止。
_ALLOWED_MSGPACK_MODULES = [
    ("app.models.schemas", "Document"),
    ("app.models.schemas", "IntentResult"),
    ("app.models.schemas", "RouterDecision"),
]

_checkpointer: AsyncSqliteSaver | None = None
_checkpointer_initialized = False


def _init_checkpointer() -> AsyncSqliteSaver | None:
    """懒初始化 AsyncSqliteSaver（SQLite 文件持久化，零外部服务）。

    初始化失败不阻塞服务启动，仅降级为单轮问答（多轮记忆失效）。
    """
    global _checkpointer, _checkpointer_initialized
    if _checkpointer_initialized:
        return _checkpointer
    _checkpointer_initialized = True

    try:
        import aiosqlite

        Path(settings.checkpoint_db_path).parent.mkdir(parents=True, exist_ok=True)

        async def _setup() -> AsyncSqliteSaver:
            conn = await aiosqlite.connect(settings.checkpoint_db_path)
            serde = JsonPlusSerializer(
                allowed_msgpack_modules=_ALLOWED_MSGPACK_MODULES
            )
            saver = AsyncSqliteSaver(conn, serde=serde)
            await saver.setup()
            return saver

        _checkpointer = asyncio.run(_setup())
    except Exception as exc:  # noqa: BLE001
        logger.warning("checkpointer 初始化失败，多轮记忆降级为单轮: %s", exc)
        _checkpointer = None
    return _checkpointer


def build_graph():
    """构建并编译问答状态图（带 checkpointer 以支持多轮记忆）。"""
    graph = StateGraph(GraphState)

    graph.add_node("classify", nodes.classify_node)
    graph.add_node("route", nodes.route_node)
    graph.add_node("retrieve", nodes.retrieve_node)
    graph.add_node("web_fallback", nodes.web_fallback_node)
    graph.add_node("generate", nodes.generate_node)
    graph.add_node("clarify", nodes.clarify_node)

    graph.add_edge(START, "classify")
    graph.add_conditional_edges(
        "classify",
        nodes.route_after_classify,
        {"clarify": "clarify", "route": "route"},
    )
    graph.add_edge("route", "retrieve")
    graph.add_conditional_edges(
        "retrieve",
        nodes.route_after_retrieve,
        {"web_fallback": "web_fallback", "generate": "generate"},
    )
    graph.add_edge("web_fallback", "generate")
    graph.add_edge("generate", END)
    graph.add_edge("clarify", END)

    checkpointer = _init_checkpointer()
    if checkpointer is not None:
        return graph.compile(checkpointer=checkpointer)
    return graph.compile()


rag_graph = build_graph()


def _build_references(docs: list, web_docs: list) -> list[dict]:
    return [
        {
            "id": d.id,
            "content": d.content[:300],
            "score": d.score,
            "source": d.metadata.get("source", "local"),
            "title": d.metadata.get("title", ""),
            "filename": d.metadata.get("filename", ""),
        }
        for d in (docs + web_docs)
    ]


def _initial_state(query: str, user_role: str | None) -> dict:
    # messages 首元素即当前提问；后续由 checkpointer 自动累积历史
    return {
        "query": query,
        "user_role": user_role,
        "messages": [HumanMessage(content=query)],
        "docs": [],
        "web_docs": [],
    }


def _config(session_id: str | None) -> dict | None:
    """按 session_id 构造 checkpointer config（thread_id 隔离会话）。"""
    if not session_id:
        return None
    return {"configurable": {"thread_id": session_id}}


async def answer(
    query: str, user_role: str | None = None, session_id: str | None = None
) -> dict:
    """非流式问答，响应结构与旧版 orchestrator 保持一致。"""
    state = await rag_graph.ainvoke(
        _initial_state(query, user_role), config=_config(session_id)
    )
    intent = state.get("intent")
    return {
        "answer": state.get("answer", ""),
        "references": _build_references(
            state.get("docs", []), state.get("web_docs", [])
        ),
        "intent": intent.model_dump() if intent else {},
        "from_web": bool(state.get("web_docs")),
        "needs_clarification": bool(state.get("needs_clarification")),
    }


async def stream_answer(
    query: str,
    user_role: str | None = None,
    session_id: str | None = None,
) -> AsyncIterator[str]:
    """流式问答，产出与旧版一致的 JSON 事件串（token* + done）。"""
    final: dict = {}
    async for mode, payload in rag_graph.astream(
        _initial_state(query, user_role),
        config=_config(session_id),
        stream_mode=["messages", "updates"],
    ):
        if mode == "messages":
            chunk, meta = payload
            if (
                meta.get("langgraph_node") == "generate"
                and isinstance(chunk, AIMessageChunk)
                and chunk.content
            ):
                yield json.dumps({"event": "token", "data": chunk.content})
        elif isinstance(payload, dict):
            for update in payload.values():
                if isinstance(update, dict):
                    final.update(update)

    yield json.dumps(
        {
            "event": "done",
            "answer": final.get("answer", ""),
            "references": _build_references(
                final.get("docs", []), final.get("web_docs", [])
            ),
            "from_web": bool(final.get("web_docs")),
            "needs_clarification": bool(final.get("needs_clarification")),
        }
    )
