# backend/app/core/retriever_agent.py
from app.models.schemas import RouterDecision, Document
from app.tools.vector_search import VectorSearchTool
from app.tools.keyword_search import KeywordSearchTool
from app.tools.hybrid_search import HybridSearchTool
from app.tools.web_search import WebSearchTool
from app.tools.reranker import RerankerTool
from app.config.settings import settings


class RetrieverAgent:
    """检索 Agent - 编排执行检索计划"""

    def __init__(self):
        self.tools = {
            "vector": VectorSearchTool(),
            "keyword": KeywordSearchTool(),
            "hybrid": HybridSearchTool(),
            "web": WebSearchTool(),
        }
        self.reranker = RerankerTool()

    async def retrieve(self, query: str, decision: RouterDecision) -> tuple[list[Document], bool]:
        """执行检索，返回 (文档列表, 是否需要联网搜索)"""
        all_docs: list[Document] = []
        needs_web = decision.needs_web_search

        # 执行各策略检索
        for strategy in decision.search_strategies:
            if strategy in self.tools:
                result = await self.tools[strategy].execute(query, top_k=settings.top_k)
                if result.success:
                    all_docs.extend(result.data)

        # 去重（按 id）
        seen = set()
        unique_docs = []
        for doc in all_docs:
            if doc.id not in seen:
                seen.add(doc.id)
                unique_docs.append(doc)

        if not unique_docs:
            return [], True

        # 重排序
        reranked = await self.reranker.execute(query, unique_docs, top_k=settings.top_k)
        reranked_docs = reranked.data if reranked.success else unique_docs[:settings.top_k]

        # 判断平均分是否低于阈值，决定是否需要联网搜索
        if reranked_docs:
            avg_score = sum(d.score for d in reranked_docs) / len(reranked_docs)
            if avg_score < settings.drop_threshold:
                needs_web = True

        return reranked_docs, needs_web

    async def web_fallback(self, query: str) -> list[Document]:
        """联网搜索兜底"""
        result = await self.tools["web"].execute(query)
        return result.data if result.success else []
