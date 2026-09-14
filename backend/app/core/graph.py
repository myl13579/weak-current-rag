# backend/app/core/graph.py
"""LangGraph 编排图 —— 替代原手写串行 orchestrator。

图结构（对应七阶段 pipeline）：
    START → classify ─(confidence<0.3)→ clarify → END
                   └──→ route → retrieve ─(needs_web)→ web_fallback → generate → END
                                        └────────────→ generate → END

F20 对话记忆：通过 `AsyncSqliteSaver` checkpointer + `messages` 的 `add_messages`
reducer 实现多轮上下文累积。同一 `thread_id`（= session_id）的多次调用会自动
追加历史消息，生成节点据此获得多轮上下文；状态持久化到 SQLite 文件，零外部服务。

checkpointer 必须在服务事件循环内初始化（见 `init_checkpointer`，由 main.py 的
lifespan 调用）。原实现在模块导入期用 `asyncio.run()` 建连接，而 uvicorn 是在已
运行的事件循环里导入应用的，于是初始化必然抛 RuntimeError、多轮记忆静默失效。
"""
import json
import logging
import uuid
from pathlib import Path
from typing import AsyncIterator

from langchain_core.messages import AIMessageChunk, HumanMessage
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

_checkpointer = None
_checkpointer_conn = None


async def init_checkpointer() -> bool:
    """在服务事件循环内初始化 checkpointer，成功后重建带记忆的图。

    返回是否可用。依赖缺失或初始化失败时返回 False（降级为单轮问答），
    不阻塞服务启动 —— 与旧实现的差异是：旧实现在导入期调用 asyncio.run()，
    而 uvicorn 的导入发生在已运行的事件循环中，导致必然失败。
    """
    global _checkpointer, _checkpointer_conn, rag_graph
    if _checkpointer is not None:
        return True

    try:
        import aiosqlite
        from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
        from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
    except ImportError as exc:
        logger.warning("checkpointer 依赖缺失，多轮记忆不可用: %s", exc)
        return False

    try:
        Path(settings.checkpoint_db_path).parent.mkdir(parents=True, exist_ok=True)
        conn = await aiosqlite.connect(settings.checkpoint_db_path)
        saver = AsyncSqliteSaver(
            conn, serde=JsonPlusSerializer(allowed_msgpack_modules=_ALLOWED_MSGPACK_MODULES)
        )
        await saver.setup()
    except Exception as exc:  # noqa: BLE001
        logger.warning("checkpointer 初始化失败，多轮记忆不可用: %s", exc, exc_info=True)
        return False

    _checkpointer = saver
    _checkpointer_conn = conn
    rag_graph = build_graph(saver)
    logger.info("checkpointer 就绪，多轮对话记忆已启用")
    return True


async def close_checkpointer() -> None:
    """释放 checkpointer 连接（服务关闭时调用）。"""
    global _checkpointer, _checkpointer_conn
    if _checkpointer_conn is not None:
        try:
            await _checkpointer_conn.close()
        except Exception:  # noqa: BLE001
            logger.warning("checkpointer 连接关闭失败", exc_info=True)
    _checkpointer = None
    _checkpointer_conn = None


def build_graph(checkpointer=None):
    """构建并编译问答状态图。传入 checkpointer 即启用多轮记忆。"""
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

    if checkpointer is not None:
        return graph.compile(checkpointer=checkpointer)
    return graph.compile()


# 导入期先编译一份无记忆的图，保证应用可启动（不因缺依赖而失败）；
# lifespan 中 init_checkpointer() 成功后会重建为带记忆的图。
rag_graph = build_graph()


def _build_references(docs: list, web_docs: list) -> list[dict]:
    """构造引用列表。

    只返回语义化来源（local/web）+ 展示用信息，**不透出 `metadata["source"]`**：
    本地文档的该字段是 `uploads/<uuid>.<ext>` 内部存储路径，与 `_format_context`
    对提示词侧的保护策略保持一致（代码审查 P1-1）。
    """
    return [
        {
            "id": d.id,
            "content": d.content[:300],
            "score": d.score,
            "source": "web" if d.metadata.get("source") == "web" else "local",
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


def _thread_id(session_id: str | None, user_id: str | None = None) -> str:
    """会话对应的 checkpointer thread_id。

    带用户前缀（`<user_id>:<session_id>`）—— session_id 由客户端生成，
    若不绑用户，任一登录用户传入他人 session_id 即可读取/污染他人的对话记忆。
    未传 user_id 时退回裸 session_id；未传 session_id 时退回一次性 id
    （带 checkpointer 的图在调用时必须提供 thread_id，否则 LangGraph 直接报错）。

    单独成函数：`delete_thread` 必须与检索用同一规则，否则会静默删错对象。
    """
    if session_id and user_id:
        return f"{user_id}:{session_id}"
    return session_id or f"ephemeral-{uuid.uuid4().hex}"


def _config(session_id: str | None, user_id: str | None = None) -> dict:
    """按 session_id 构造 checkpointer config（thread_id 隔离会话）。"""
    return {"configurable": {"thread_id": _thread_id(session_id, user_id)}}


async def delete_thread(session_id: str, user_id: str) -> bool:
    """删除某会话的对话记忆。

    只删 `chat_sessions` 行而不清 checkpoints，会让「已删除的对话」原文永久
    留在 checkpoints.db 里：既持续占用空间，也与用户对「删除」的预期不符
    （代码审查 P2-6）。checkpointer 不可用时返回 False（本就没有记忆）。
    """
    if _checkpointer is None:
        return False

    thread_id = _thread_id(session_id, user_id)
    try:
        await _checkpointer.adelete_thread(thread_id)
        return True
    except Exception:  # noqa: BLE001
        logger.warning("清理对话记忆失败 thread_id=%s", thread_id, exc_info=True)
        return False


async def answer(
    query: str,
    user_role: str | None = None,
    session_id: str | None = None,
    user_id: str | None = None,
) -> dict:
    """非流式问答，响应结构与流式 done 帧保持一致。"""
    state = await rag_graph.ainvoke(
        _initial_state(query, user_role), config=_config(session_id, user_id)
    )
    intent = state.get("intent")
    return {
        "answer": state.get("answer", ""),
        "references": _build_references(
            state.get("docs", []), state.get("web_docs", [])
        ),
        # 无意图时返回 None，而不是空 dict —— 出参模型声明为 Optional，
        # 空 dict 会因缺少必填字段导致响应校验失败
        "intent": intent.model_dump(exclude={"raw_query"}) if intent else None,
        "from_web": bool(state.get("web_docs")),
        "needs_clarification": bool(state.get("needs_clarification")),
    }


async def stream_answer(
    query: str,
    user_role: str | None = None,
    session_id: str | None = None,
    user_id: str | None = None,
) -> AsyncIterator[str]:
    """流式问答，产出与旧版一致的 JSON 事件串（token* + done）。"""
    final: dict = {}
    async for mode, payload in rag_graph.astream(
        _initial_state(query, user_role),
        config=_config(session_id, user_id),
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
            # 与非流式 answer() 同构：流式链路此前缺少 intent，导致同一字段
            # 只在一条链路上可用（代码审查 P2-2b）
            "intent": (
                final["intent"].model_dump(exclude={"raw_query"})
                if final.get("intent")
                else None
            ),
            "from_web": bool(final.get("web_docs")),
            "needs_clarification": bool(final.get("needs_clarification")),
        }
    )
