# backend/app/core/state.py
"""LangGraph 图状态定义 —— 各节点通过读写此结构传递中间结果。"""
from typing import TypedDict

from app.models.schemas import Document, IntentResult, RouterDecision


class GraphState(TypedDict, total=False):
    """问答图状态。total=False 表示节点只需返回自己更新的字段。"""

    query: str
    user_role: str | None
    intent: IntentResult
    decision: RouterDecision
    docs: list[Document]
    web_docs: list[Document]
    needs_web: bool
    answer: str
    needs_clarification: bool
