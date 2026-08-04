# backend/app/tools/reranker.py
import httpx
from app.tools.base import BaseTool
from app.models.schemas import Document, ToolResult
from app.config.settings import settings


class RerankerTool(BaseTool):
    name = "reranker"
    description = "Cross-Encoder 重排序，提升 TOP-K 检索质量"

    async def execute(self, query: str, docs: list[Document], top_k: int = 3) -> ToolResult:
        if not docs:
            return ToolResult(success=True, data=[])

        if len(docs) <= top_k:
            return ToolResult(success=True, data=docs[:top_k])

        # 如果有 Cohere API key，调用 Cohere Rerank API
        if settings.cohere_api_key:
            try:
                async with httpx.AsyncClient(timeout=30) as client:
                    resp = await client.post(
                        "https://api.cohere.com/v1/rerank",
                        headers={
                            "Authorization": f"Bearer {settings.cohere_api_key}",
                            "Content-Type": "application/json",
                        },
                        json={
                            "model": settings.reranker_model,
                            "query": query,
                            "documents": [d.content for d in docs],
                            "top_n": top_k,
                        },
                    )
                    if resp.status_code == 200:
                        results = resp.json().get("results", [])
                        reranked = []
                        for r in results:
                            doc = docs[r["index"]]
                            doc.score = r["relevance_score"]
                            reranked.append(doc)
                        return ToolResult(success=True, data=reranked)
            except Exception:
                pass  # fallback to simple sort

        # Fallback: 按原分数排序截取
        sorted_docs = sorted(docs, key=lambda d: d.score, reverse=True)
        return ToolResult(success=True, data=sorted_docs[:top_k])
