# backend/app/services/vector_store.py
"""向量存储抽象层。

- PostgreSQL：使用 pgvector 的 `<=>` 余弦距离，索引在库内完成。
- SQLite（零依赖默认）：向量以 JSON 存储，在应用层用 numpy 之外的原生计算做
  余弦相似度暴力检索。适用于本地开发与中小规模知识库（千级 chunk）。

检索工具与上传接口都只依赖本模块，从而与具体数据库解耦。
"""
import json
import math

from sqlalchemy import text

from app.config.settings import settings
from app.services.storage import db, json_field


def _cosine(left: list[float], right: list[float]) -> float:
    dot = 0.0
    norm_left = 0.0
    norm_right = 0.0
    for a, b in zip(left, right):
        dot += a * b
        norm_left += a * a
        norm_right += b * b
    if norm_left == 0.0 or norm_right == 0.0:
        return 0.0
    return dot / (math.sqrt(norm_left) * math.sqrt(norm_right))


class VectorStore:
    """文档向量读写。"""

    @property
    def _is_postgres(self) -> bool:
        return settings.db_backend == "postgres"

    def upsert_chunks(
        self,
        chunks: list[tuple[str, str, dict, str]],
        embeddings: list[list[float]],
    ) -> int:
        """写入分块向量。chunks 元素为 (id, content, metadata, doc_type)。"""
        if self._is_postgres:
            statement = text("""
                INSERT INTO documents (id, content, metadata, doc_type, embedding)
                VALUES (:id, :content, CAST(:metadata AS jsonb), :doc_type,
                        CAST(:embedding AS vector))
                ON CONFLICT (id) DO NOTHING
            """)
            params = [
                {
                    "id": chunk_id,
                    "content": content,
                    "metadata": json.dumps(metadata, ensure_ascii=False),
                    "doc_type": doc_type,
                    "embedding": str(vector),
                }
                for (chunk_id, content, metadata, doc_type), vector in zip(
                    chunks, embeddings
                )
            ]
        else:
            statement = text("""
                INSERT INTO documents (id, content, metadata, doc_type, embedding)
                VALUES (:id, :content, :metadata, :doc_type, :embedding)
                ON CONFLICT (id) DO NOTHING
            """)
            params = [
                {
                    "id": chunk_id,
                    "content": content,
                    "metadata": json.dumps(metadata, ensure_ascii=False),
                    "doc_type": doc_type,
                    "embedding": json.dumps(vector),
                }
                for (chunk_id, content, metadata, doc_type), vector in zip(
                    chunks, embeddings
                )
            ]

        session = db.get_session()
        try:
            for param in params:
                session.execute(statement, param)
            session.commit()
            return len(params)
        finally:
            session.close()

    def replace_document(
        self, filename: str, uploaded_by: str
    ) -> tuple[int, list[str]]:
        """删除指定上传者名下的同名旧文档，返回 (删除行数, 旧物理文件路径列表)。

        分块 id 由随机 uuid 生成，`ON CONFLICT (id) DO NOTHING` 永不冲突，
        因此重复上传同一文件会成倍堆积，上传流程必须先清旧再写新（L10）。

        替换边界是 `(uploaded_by, filename)` 而非仅 `filename`：原实现按文件名
        全局删除，两个用户上传同名文件会互相顶掉（代码审查 P2-5）。

        返回旧的 `source` 路径是为了让调用方顺带清理物理文件，否则 uploads
        目录只增不减。
        """
        filename_expr = json_field("metadata", "filename")
        uploader_expr = json_field("metadata", "uploaded_by")
        source_expr = json_field("metadata", "source")
        where = f"{filename_expr} = :filename AND {uploader_expr} = :uploader"
        params = {"filename": filename, "uploader": uploaded_by}

        session = db.get_session()
        try:
            rows = session.execute(
                text(f"SELECT DISTINCT {source_expr} AS source FROM documents WHERE {where}"),
                params,
            ).fetchall()
            result = session.execute(text(f"DELETE FROM documents WHERE {where}"), params)
            session.commit()
            deleted = result.rowcount or 0
        finally:
            session.close()

        stale = [r._mapping["source"] for r in rows if r._mapping["source"]]
        return deleted, stale

    def search(
        self, query_vector: list[float], top_k: int = 5, min_score: float = 0.0
    ) -> list[tuple[str, str, dict, str, float]]:
        """返回 [(id, content, metadata, doc_type, score)]，按相似度降序。"""
        if not query_vector:
            return []
        if self._is_postgres:
            return self._search_postgres(query_vector, top_k, min_score)
        return self._search_sqlite(query_vector, top_k, min_score)

    def _search_postgres(self, query_vector, top_k, min_score):
        session = db.get_session()
        try:
            rows = session.execute(
                text("""
                    SELECT id, content, metadata, doc_type,
                           1 - (embedding <=> CAST(:qv AS vector)) AS score
                    FROM documents
                    WHERE embedding IS NOT NULL
                    ORDER BY embedding <=> CAST(:qv AS vector)
                    LIMIT :k
                """),
                {"qv": str(query_vector), "k": top_k},
            ).fetchall()
        finally:
            session.close()

        results = []
        for row in rows:
            m = row._mapping
            score = float(m["score"]) if m["score"] is not None else 0.0
            if score > min_score:
                results.append(
                    (m["id"], m["content"], m["metadata"] or {}, m["doc_type"], score)
                )
        return results

    def _search_sqlite(self, query_vector, top_k, min_score):
        session = db.get_session()
        try:
            rows = session.execute(
                text(
                    "SELECT id, content, metadata, doc_type, embedding "
                    "FROM documents WHERE embedding IS NOT NULL"
                )
            ).fetchall()
        finally:
            session.close()

        scored = []
        for row in rows:
            m = row._mapping
            try:
                vector = json.loads(m["embedding"])
            except (TypeError, ValueError):
                continue
            score = _cosine(query_vector, vector)
            if score <= min_score:
                continue
            try:
                metadata = json.loads(m["metadata"]) if m["metadata"] else {}
            except (TypeError, ValueError):
                metadata = {}
            scored.append((m["id"], m["content"], metadata, m["doc_type"], score))

        scored.sort(key=lambda item: item[4], reverse=True)
        return scored[:top_k]


vector_store = VectorStore()
