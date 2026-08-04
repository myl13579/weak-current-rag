# backend/app/tools/vector_search.py
from app.tools.base import BaseTool
from app.models.schemas import Document, ToolResult
from app.services.embedding import embedding_service
from app.services.storage import db


class VectorSearchTool(BaseTool):
    name = "vector_search"
    description = "语义向量检索，基于文本语义相关性搜索知识库"

    async def execute(self, query: str, top_k: int = 5) -> ToolResult:
        try:
            query_vector = await embedding_service.embed_text(query)
            session = db.get_session()
            try:
                from sqlalchemy import text
                rows = session.execute(
                    text("""
                        SELECT id, content, metadata, doc_type,
                               1 - (embedding <=> CAST(:query_vector AS vector)) as score
                        FROM documents
                        WHERE embedding IS NOT NULL
                        ORDER BY embedding <=> CAST(:query_vector AS vector)
                        LIMIT :top_k
                    """),
                    {"query_vector": str(query_vector), "top_k": top_k},
                ).fetchall()

                docs = [
                    Document(
                        id=row[0], content=row[1],
                        metadata=dict(row[2]) if row[2] else {},
                        doc_type=row[3], score=float(row[4]),
                    )
                    for row in rows if row[4] and float(row[4]) > 0.0
                ]
                return ToolResult(success=True, data=docs)
            finally:
                session.close()
        except Exception as e:
            return ToolResult(success=False, data=[], error=str(e))
