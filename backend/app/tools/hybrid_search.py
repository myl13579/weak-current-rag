# backend/app/tools/hybrid_search.py
from app.tools.base import BaseTool
from app.models.schemas import Document, ToolResult
from app.tools.vector_search import VectorSearchTool
from app.tools.keyword_search import KeywordSearchTool


class HybridSearchTool(BaseTool):
    name = "hybrid_search"
    description = "混合检索（向量 + 关键词），RRF 融合排序"

    def __init__(self):
        self.vector_tool = VectorSearchTool()
        self.keyword_tool = KeywordSearchTool()

    async def execute(self, query: str, top_k: int = 5) -> ToolResult:
        vec_result = await self.vector_tool.execute(query, top_k=top_k * 2)
        kw_result = await self.keyword_tool.execute(query, top_k=top_k * 2)

        if not vec_result.success and not kw_result.success:
            return ToolResult(success=False, data=[], error="Both searches failed")

        # RRF 融合: score = 1 / (rank + k), k=60
        k = 60
        scores: dict[str, float] = {}
        doc_map: dict[str, Document] = {}

        for rank, doc in enumerate(vec_result.data):
            scores[doc.id] = scores.get(doc.id, 0) + 1 / (rank + k)
            doc_map[doc.id] = doc

        for rank, doc in enumerate(kw_result.data):
            scores[doc.id] = scores.get(doc.id, 0) + 1 / (rank + k)
            if doc.id not in doc_map:
                doc_map[doc.id] = doc

        sorted_docs = sorted(
            doc_map.values(),
            key=lambda d: scores.get(d.id, 0),
            reverse=True,
        )[:top_k]

        for doc in sorted_docs:
            doc.score = scores.get(doc.id, 0)

        return ToolResult(success=True, data=sorted_docs)
