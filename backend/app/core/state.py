# backend/app/core/state.py
"""LangGraph 图状态定义 —— 各节点通过读写此结构传递中间结果。

`messages` 字段使用 `add_messages` reducer，配合 checkpointer 自动累积多轮
对话历史（F20 对话记忆）：同一 thread_id 的多次调用，历史消息会自动追加，
生成节点据此获得多轮上下文。
"""
from typing import Annotated, TypedDict

from langchain_core.messages import AnyMessage
from langgraph.graph.message import add_messages

from app.models.schemas import Document, IntentResult, RouterDecision


class GraphState(TypedDict, total=False):
    """问答图状态。total=False 表示节点只需返回自己更新的字段。"""

    query: str
    user_role: str | None
    # 多轮对话消息（checkpointer 自动累积；首个元素即当前提问）
    messages: Annotated[list[AnyMessage], add_messages]
    intent: IntentResult
    decision: RouterDecision
    docs: list[Document]
    web_docs: list[Document]
    needs_web: bool
    answer: str
    needs_clarification: bool
    # LLM 不可用时的原因（未配置 / SDK 缺失 / 上游报错），用于区分澄清出口
    llm_error: str
