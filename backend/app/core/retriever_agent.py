# backend/app/core/retriever_agent.py
"""联网搜索兜底（阶段 5）。

检索主路径已由 `retrievers/hybrid_retriever.py`（LangChain EnsembleRetriever）承担，
此处仅保留知识库检索不足时的联网兜底能力。
"""
from app.models.schemas import Document
from app.tools.web_search import WebSearchTool


class RetrieverAgent:
    """联网搜索兜底。"""

    def __init__(self):
        self.web_tool = WebSearchTool()

    async def web_fallback(self, query: str) -> list[Document]:
        """联网搜索兜底：知识库未命中时从互联网获取公开资料。"""
        result = await self.web_tool.execute(query)
        return result.data if result.success else []
