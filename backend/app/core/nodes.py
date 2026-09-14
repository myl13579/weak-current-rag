# backend/app/core/nodes.py
"""LangGraph 节点定义 —— 七阶段 pipeline 的图化实现。

每个节点只负责一个阶段，中间结果通过 GraphState 传递。
检索/路由/重排复用既有实现，避免重复造轮子。
"""
from typing import Literal

import logging

from langchain_core.messages import AIMessage
from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate
from pydantic import BaseModel, Field

from app.config.settings import settings
from app.core.intent_classifier import IntentClassifier
from app.core.knowledge_router import KnowledgeRouter
from app.core.prompts import (
    ANSWER_USER_TEMPLATE,
    CLARIFY_MESSAGE,
    LLM_UNAVAILABLE_MESSAGE,
    ROLE_PROMPTS,
)
from app.core.retriever_agent import RetrieverAgent
from app.core.state import GraphState
from app.models.schemas import Document, IntentResult
from app.retrievers.hybrid_retriever import build_hybrid_retriever
from app.retrievers.tool_retriever import RETRIEVER_KEY, from_lc_document
from app.services.llm_factory import get_chat_model, is_llm_configured
from app.services.prompt_service import prompt_service

logger = logging.getLogger(__name__)


class IntentSchema(BaseModel):
    """意图分类的结构化输出 schema（与 IntentResult 对齐，去掉 raw_query）。"""

    role: Literal["user", "engineer", "designer", "manager"] = Field(description="提问者角色")
    intent_type: Literal["query", "compare", "operation", "clarification"] = Field(
        description="意图类型"
    )
    entities: list[str] = Field(default_factory=list, description="问题中的关键实体")
    confidence: float = Field(ge=0.0, le=1.0, description="分类置信度")


_router = KnowledgeRouter()
_retriever = RetrieverAgent()
_legacy_classifier = IntentClassifier()


async def classify_node(state: GraphState) -> dict:
    """阶段 1：意图分类。LangChain 结构化输出，异常时回退旧实现。

    注意：DeepSeek 不支持 OpenAI 的 response_format（JSON mode），
    因此必须用 `method="function_calling"`（DeepSeek 支持 tool calling）。

    LLM 不可用（未配置 / SDK 缺失 / 上游报错）时记录 `llm_error`，交给澄清出口
    给出明确原因。否则异常被吞掉后置信度恒为 0，会被误报成「我没理解您的问题」。
    """
    query = state["query"]
    intent: IntentResult | None = None
    llm_error: str | None = None

    if not is_llm_configured():
        llm_error = "LLM 未配置或对应 SDK 缺失"
    else:
        try:
            structured = get_chat_model(temperature=0.0).with_structured_output(
                IntentSchema, method="function_calling"
            )
            parsed: IntentSchema = await structured.ainvoke(
                [("system", prompt_service.get("intent_classifier")), ("user", query)]
            )
            intent = IntentResult(
                role=parsed.role,
                intent_type=parsed.intent_type,
                entities=parsed.entities,
                confidence=parsed.confidence,
                raw_query=query,
            )
        except Exception as exc:  # noqa: BLE001
            # 结构化输出失败时用 JSON 解析兜底；兜底也失败会返回 confidence=0
            logger.warning(
                "意图分类结构化输出失败，回退 JSON 解析 query=%r", query, exc_info=True
            )
            intent = await _legacy_classifier.classify(query)
            if intent.confidence <= 0.0:
                detail = type(exc).__name__
                status = getattr(exc, "status_code", None)
                if status:
                    detail += f" HTTP {status}"
                llm_error = f"LLM 调用失败（{detail}）"

    if intent is None:
        logger.warning("意图分类不可用（%s），使用默认意图 query=%r", llm_error, query)
        intent = IntentResult(intent_type="query", confidence=0.0, raw_query=query)

    # 用户手动选择的角色优先于 LLM 猜测
    user_role = state.get("user_role")
    if user_role in ("user", "engineer", "designer", "manager"):
        intent.role = user_role

    result: dict = {"intent": intent}
    if llm_error:
        result["llm_error"] = llm_error
    return result


def route_after_classify(state: GraphState) -> Literal["clarify", "route"]:
    """条件边 1：低置信度走澄清分支（阈值与 KnowledgeRouter 共用同一常量）。"""
    if state["intent"].confidence < settings.low_confidence_threshold:
        return "clarify"
    return "route"


def route_node(state: GraphState) -> dict:
    """阶段 2：知识路由，决定检索策略。"""
    return {"decision": _router.decide(state["intent"])}


async def retrieve_node(state: GraphState) -> dict:
    """阶段 3-4：混合检索（EnsembleRetriever 加权 RRF）+ 重排（LangChain 组件）。"""
    decision = state["decision"]
    retriever = build_hybrid_retriever(
        decision.search_strategies, decision.weights, k=settings.top_k
    )
    lc_docs = await retriever.ainvoke(state["query"])

    docs: list[Document] = []
    seen: set[str] = set()
    for lc_doc in lc_docs:
        doc = from_lc_document(lc_doc)
        if doc.id in seen:
            continue
        seen.add(doc.id)
        docs.append(doc)

    if not docs:
        return {"docs": [], "needs_web": True, "web_docs": []}

    # 质量判定只用向量路的分数：融合后的 docs 来自不同检索器，分值量纲不可比。
    # 关键词路在 SQLite 下恒为 1.0（KeywordSearchTool._SQLITE_MATCH_SCORE），
    # 混入均值会系统性抬高分数、使本应触发的联网兜底被静默跳过（代码审查 P2-15）。
    vector_scores = [
        d.score for d in docs if d.metadata.get(RETRIEVER_KEY) == "vector"
    ]
    score_pool = vector_scores or [d.score for d in docs]
    avg_score = sum(score_pool) / len(score_pool)
    needs_web = decision.needs_web_search or avg_score < settings.drop_threshold
    return {"docs": docs, "needs_web": needs_web, "web_docs": []}


def route_after_retrieve(state: GraphState) -> Literal["web_fallback", "generate"]:
    """条件边 2：检索质量不足时走联网兜底。"""
    return "web_fallback" if state.get("needs_web") else "generate"


async def web_fallback_node(state: GraphState) -> dict:
    """阶段 5：联网搜索兜底。"""
    return {"web_docs": await _retriever.web_fallback(state["query"])}


def clarify_node(state: GraphState) -> dict:
    """澄清出口：区分「意图置信度不足」与「LLM 不可用」两种原因。"""
    llm_error = state.get("llm_error")
    if llm_error:
        logger.warning("LLM 不可用，跳过检索与生成: %s", llm_error)
        answer = LLM_UNAVAILABLE_MESSAGE.format(reason=llm_error)
        return {
            "answer": answer,
            "needs_clarification": False,
            "docs": [],
            "web_docs": [],
            "messages": [AIMessage(content=answer)],
        }

    return {
        "answer": CLARIFY_MESSAGE,
        "needs_clarification": True,
        "docs": [],
        "web_docs": [],
        "messages": [AIMessage(content=CLARIFY_MESSAGE)],
    }


def _format_context(docs: list[Document], web_docs: list[Document]) -> tuple[str, str]:
    """把检索结果整理为提示词上下文（沿用旧版格式，保证回答风格一致）。

    引用标记优先用规范编号 / 展示文件名，**不使用 metadata["source"]** ——
    后者是 `uploads/<uuid>.<ext>` 这类内部存储路径，会诱使模型在回答正文里
    复述内部路径。
    """
    context_parts = []
    for i, doc in enumerate(docs):
        spec_id = doc.metadata.get("spec_id", "")
        filename = doc.metadata.get("filename", "")
        title = doc.metadata.get("title", "")
        label = spec_id or filename or title or "本地知识库"
        header = f"## 参考片段 {i + 1} [{label}]"
        if title:
            header += f"\n标题: {title}"
        context_parts.append(f"{header}\n{doc.content}")

    web_context = ""
    if web_docs:
        web_parts = [
            f"## 网络资料 {i + 1}: {d.metadata.get('title', '网络资料')}\n"
            f"{d.content}\n来源: {d.metadata.get('url', '')}"
            for i, d in enumerate(web_docs)
        ]
        web_context = "\n\n---\n\n以下为网络搜索结果补充：\n" + "\n\n".join(web_parts)

    return "\n\n".join(context_parts), web_context


def _format_history(messages: list) -> str:
    """把历史对话消息格式化为纯文本上下文（F20 多轮记忆）。

    `messages` 由 checkpointer 的 `add_messages` 自动累积，最后一条通常是
    当前提问，历史为前面的部分。
    """
    if not messages:
        return "（无历史对话）"
    lines = []
    for m in messages:
        role = "用户" if m.type == "human" else "助手"
        content = m.content if isinstance(m.content, str) else str(m.content)
        lines.append(f"{role}: {content}")
    return "\n".join(lines)


async def generate_node(state: GraphState):
    """阶段 6：生成回答（流式，逐 token 产出）。

    逐字输出由 graph 的 `stream_mode="messages"` 捕获（它监听 LLM 的 token
    回调，不需要节点自己 yield chunk）；本节点只在结束时把**一条**完整
    AIMessage 写入 state，供 checkpointer 累积多轮记忆。

    历史缺陷：原实现逐 token `yield {"messages": [AIMessageChunk(...)]}`，
    而 `add_messages` 不合并无 id 的 chunk，导致每个 token 变成一条独立消息、
    多轮历史被污染成「助手: 你 / 助手: 好」，checkpoint 也随之线性膨胀。
    """
    intent = state["intent"]
    context, web_context = _format_context(
        state.get("docs", []), state.get("web_docs", [])
    )

    # F20：多轮历史（checkpointer 累积的消息，去掉最后一条当前提问）
    messages = state.get("messages", [])
    history = _format_history(messages[:-1] if len(messages) > 1 else [])

    # 防御性分支：正常路径下不可达 —— LLM 未配置/调用失败时 `classify_node` 已
    # 写入 `llm_error` 且置信度为 0，条件边必然走 clarify 出口。保留是为了在
    # 「运行期配置被改写」这类极端情况下仍返回可读提示而不是空回答（P3-1）。
    if not is_llm_configured():
        fallback = (
            "⚠️ 未配置 LLM API Key，无法生成回答。"
            "请在 backend/.env 中设置 DEEPSEEK_API_KEY 后重启服务。"
        )
        yield {
            "answer": fallback,
            "needs_clarification": False,
            "messages": [AIMessage(content=fallback)],
        }
        return

    prompt = ChatPromptTemplate.from_messages(
        [
            ("system", prompt_service.get("answer_generator")),
            ("user", ANSWER_USER_TEMPLATE),
        ]
    )
    chain = prompt | get_chat_model() | StrOutputParser()
    inputs = {
        "role_prompt": ROLE_PROMPTS.get(intent.role, ROLE_PROMPTS["user"]),
        "history": history,
        "context": context,
        "web_context": web_context,
        "query": state["query"],
    }
    parts: list[str] = []
    try:
        async for chunk in chain.astream(inputs):
            parts.append(chunk)
    except Exception as exc:  # noqa: BLE001
        logger.warning("回答生成失败 query=%s", state.get("query"), exc_info=True)
        detail = type(exc).__name__
        status = getattr(exc, "status_code", None)
        if status:
            detail += f" HTTP {status}"
        answer = (
            f"⚠️ 生成回答失败（{detail}）。请检查 LLM 配置、账户余额与网络连通性。"
        )
        yield {
            "answer": answer,
            "needs_clarification": False,
            "messages": [AIMessage(content=answer)],
        }
        return

    answer = "".join(parts)
    # 只在结束时落一条完整消息（token 流由 stream_mode="messages" 负责）
    yield {
        "answer": answer,
        "needs_clarification": False,
        "messages": [AIMessage(content=answer)],
    }
