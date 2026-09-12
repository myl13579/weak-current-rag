# backend/app/core/graph.py
"""LangGraph 编排图 —— 替代原手写串行 orchestrator。

图结构（对应七阶段 pipeline）：
    START → classify ─(confidence<0.3)→ clarify → END
                   └──→ route → retrieve ─(needs_web)→ web_fallback → generate → END
                                        └────────────→ generate → END
"""
import json
from typing import AsyncIterator

from langchain_core.messages import AIMessageChunk
from langgraph.graph import END, START, StateGraph

from app.core import nodes
from app.core.state import GraphState


def build_graph():
    """构建并编译问答状态图。"""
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
    return {"query": query, "user_role": user_role, "docs": [], "web_docs": []}


async def answer(query: str, user_role: str | None = None) -> dict:
    """非流式问答，响应结构与旧版 orchestrator 保持一致。"""
    state = await rag_graph.ainvoke(_initial_state(query, user_role))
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
    query: str, user_role: str | None = None
) -> AsyncIterator[str]:
    """流式问答，产出与旧版一致的 JSON 事件串（token* + done）。"""
    final: dict = {}
    async for mode, payload in rag_graph.astream(
        _initial_state(query, user_role), stream_mode=["messages", "updates"]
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
