# backend/app/tools/vector_search.py
import logging

from app.models.schemas import Document, ToolResult
from app.services.embedding import embedding_service
from app.services.vector_store import vector_store
from app.tools.base import BaseTool

logger = logging.getLogger(__name__)

# M2 修复：对外统一返回通用错误，内部细节（SQL/路径/堆栈）仅入日志，避免信息泄露
_GENERIC_ERROR = "检索服务暂不可用，请稍后重试"


class VectorSearchTool(BaseTool):
    name = "vector_search"
    description = "语义向量检索，基于文本语义相关性搜索知识库"

    async def execute(self, query: str, top_k: int = 5) -> ToolResult:
        try:
            query_vector = await embedding_service.embed_text(query)
            rows = vector_store.search(query_vector, top_k=top_k, min_score=0.0)
            docs = [
                Document(
                    id=row[0],
                    content=row[1],
                    metadata=row[2] or {},
                    doc_type=row[3],
                    score=float(row[4]),
                )
                for row in rows
            ]
            return ToolResult(success=True, data=docs)
        except Exception:  # noqa: BLE001
            logger.exception("向量检索失败 query=%r", query)
            return ToolResult(success=False, data=[], error=_GENERIC_ERROR)
