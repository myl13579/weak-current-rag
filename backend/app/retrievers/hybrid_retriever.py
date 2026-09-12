# backend/app/retrievers/hybrid_retriever.py
"""混合检索器工厂：多策略 -> EnsembleRetriever(RRF) -> 重排压缩。

替代原手写 RRF（tools/hybrid_search.py），改用 LangChain 官方实现。
"""
from langchain_classic.retrievers import (
    ContextualCompressionRetriever,
    EnsembleRetriever,
)

from app.config.settings import settings
from app.retrievers.rerank_compressor import RerankCompressor
from app.retrievers.tool_retriever import ToolRetriever
from app.tools.keyword_search import KeywordSearchTool
from app.tools.reranker import RerankerTool
from app.tools.vector_search import VectorSearchTool

_TOOL_FACTORIES = {
    "vector": VectorSearchTool,
    "keyword": KeywordSearchTool,
}


def _resolve_strategies(strategies: list[str] | None) -> list[str]:
    """过滤可用策略并保序去重（工程师角色会重复插入 keyword）。"""
    names = [s for s in (strategies or []) if s in _TOOL_FACTORIES]
    names = list(dict.fromkeys(names))
    return names or ["vector"]


def build_hybrid_retriever(
    strategies: list[str] | None,
    weights: dict[str, float] | None = None,
    k: int | None = None,
) -> ContextualCompressionRetriever:
    """构建「融合检索 + 重排」检索器。

    单策略退化为单检索器；多策略用 EnsembleRetriever 做加权 RRF 融合。
    """
    top_k = k or settings.top_k
    candidate_k = top_k * 2
    weights = weights or {}
    names = _resolve_strategies(strategies)

    retrievers = [
        ToolRetriever(tool=_TOOL_FACTORIES[name](), k=candidate_k) for name in names
    ]

    if len(retrievers) == 1:
        base = retrievers[0]
    else:
        base = EnsembleRetriever(
            retrievers=retrievers,
            weights=[float(weights.get(name, 1.0)) for name in names],
        )

    return ContextualCompressionRetriever(
        base_compressor=RerankCompressor(tool=RerankerTool(), top_k=top_k),
        base_retriever=base,
    )
