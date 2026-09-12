# backend/app/core/nodes.py
"""LangGraph 节点定义 —— 七阶段 pipeline 的图化实现。

每个节点只负责一个阶段，中间结果通过 GraphState 传递。
检索/路由/重排复用既有实现，避免重复造轮子。
"""
from typing import Literal

from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate
from pydantic import BaseModel, Field

from app.config.settings import settings
from app.core.intent_classifier import IntentClassifier
from app.core.knowledge_router import KnowledgeRouter
from app.core.response_builder import ROLE_PROMPTS
from app.core.retriever_agent import RetrieverAgent
from app.core.state import GraphState
from app.models.schemas import Document, IntentResult
from app.retrievers.hybrid_retriever import build_hybrid_retriever
from app.retrievers.tool_retriever import from_lc_document
from app.services.llm_factory import get_chat_model

CLARIFY_MESSAGE = (
    "我没完全理解您的问题，能更具体地描述吗？例如：您是想查询某个规范标准、"
    "了解设备参数，还是需要操作指导？"
)

INTENT_SYSTEM_PROMPT = """你是一个弱电领域问答系统的意图分析器。
分析用户问题，判断提问者角色与意图类型。

角色定义：
- user: 普通用户，宽泛提问
- engineer: 施工/安装人员，关注操作细节
- designer: 设计工程师，关注标准和参数
- manager: 项目管理人员，关注成本和管理

意图类型：
- query: 知识查询
- compare: 方案/产品对比
- operation: 操作指导
- clarification: 请求澄清"""

ANSWER_SYSTEM_PROMPT = """你是弱电领域智能助手。回答时遵循：
1. 优先使用本地知识库内容回答
2. 引用来源（规范编号/章节）
3. {role_prompt}
4. 如果引用了网络资料，明确标注"以下内容来自网络搜索"
5. 不确定的内容要如实说明
6. 用中文回答"""

ANSWER_USER_TEMPLATE = (
    "基于以下资料回答问题：\n\n{context}\n\n{web_context}\n\n问题：{query}"
)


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
    """阶段 1：意图分类。LangChain 结构化输出，异常时回退旧实现。"""
    query = state["query"]
    try:
        structured = get_chat_model(temperature=0.0).with_structured_output(IntentSchema)
        parsed: IntentSchema = await structured.ainvoke(
            [("system", INTENT_SYSTEM_PROMPT), ("user", query)]
        )
        intent = IntentResult(
            role=parsed.role,
            intent_type=parsed.intent_type,
            entities=parsed.entities,
            confidence=parsed.confidence,
            raw_query=query,
        )
    except Exception:
        # M1 渐进式策略：结构化输出失败时保留旧实现兜底
        intent = await _legacy_classifier.classify(query)

    # 用户手动选择的角色优先于 LLM 猜测
    user_role = state.get("user_role")
    if user_role in ("user", "engineer", "designer", "manager"):
        intent.role = user_role

    return {"intent": intent}


def route_after_classify(state: GraphState) -> Literal["clarify", "route"]:
    """条件边 1：低置信度走澄清分支。"""
    return "clarify" if state["intent"].confidence < 0.3 else "route"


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

    avg_score = sum(d.score for d in docs) / len(docs)
    needs_web = decision.needs_web_search or avg_score < settings.drop_threshold
    return {"docs": docs, "needs_web": needs_web, "web_docs": []}


def route_after_retrieve(state: GraphState) -> Literal["web_fallback", "generate"]:
    """条件边 2：检索质量不足时走联网兜底。"""
    return "web_fallback" if state.get("needs_web") else "generate"


async def web_fallback_node(state: GraphState) -> dict:
    """阶段 5：联网搜索兜底。"""
    return {"web_docs": await _retriever.web_fallback(state["query"])}


def clarify_node(state: GraphState) -> dict:
    """低置信度澄清出口。"""
    return {
        "answer": CLARIFY_MESSAGE,
        "needs_clarification": True,
        "docs": [],
        "web_docs": [],
    }


def _format_context(docs: list[Document], web_docs: list[Document]) -> tuple[str, str]:
    """把检索结果整理为提示词上下文（沿用旧版格式，保证回答风格一致）。"""
    context_parts = []
    for i, doc in enumerate(docs):
        source = doc.metadata.get("source", "本地知识库")
        title = doc.metadata.get("title", "")
        spec_id = doc.metadata.get("spec_id", "")
        ref = f"[{spec_id}]" if spec_id else f"[来源:{source}]"
        header = f"## 参考片段 {i + 1} {ref}"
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


async def generate_node(state: GraphState) -> dict:
    """阶段 6：生成回答（LCEL 链）。"""
    intent = state["intent"]
    context, web_context = _format_context(
        state.get("docs", []), state.get("web_docs", [])
    )
    prompt = ChatPromptTemplate.from_messages(
        [("system", ANSWER_SYSTEM_PROMPT), ("user", ANSWER_USER_TEMPLATE)]
    )
    chain = prompt | get_chat_model() | StrOutputParser()
    answer = await chain.ainvoke(
        {
            "role_prompt": ROLE_PROMPTS.get(intent.role, ROLE_PROMPTS["user"]),
            "context": context,
            "web_context": web_context,
            "query": state["query"],
        }
    )
    return {"answer": answer, "needs_clarification": False}
