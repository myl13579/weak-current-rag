# backend/app/tools/keyword_search.py
from app.tools.base import BaseTool
from app.models.schemas import Document, ToolResult
from app.services.storage import db


class KeywordSearchTool(BaseTool):
    name = "keyword_search"
    description = "关键词精准检索，用于规范编号、设备型号等精确匹配"

    async def execute(self, query: str, top_k: int = 5) -> ToolResult:
        try:
            session = db.get_session()
            try:
                from sqlalchemy import text
                tsquery = " & ".join(query.strip().split())
                rows = session.execute(
                    text("""
                        SELECT id, content, metadata, doc_type,
                               ts_rank(to_tsvector('simple', content),
                                       to_tsquery('simple', :tsquery)) as score
                        FROM documents
                        WHERE to_tsvector('simple', content) @@ to_tsquery('simple', :tsquery)
                        ORDER BY score DESC
                        LIMIT :top_k
                    """),
                    {"tsquery": tsquery, "top_k": top_k},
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
