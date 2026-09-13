# backend/app/tools/keyword_search.py
"""关键词精准检索（规范编号、设备型号等）。

方言差异：
- PostgreSQL：`to_tsvector/to_tsquery` + `ts_rank` 打分。
- SQLite：无全文引擎依赖，改用 `LIKE` 多词 AND 匹配，按命中词覆盖率打分。

已知限制（双方言共有）：中文未分词，长中文句子命中率低 —— 见 README 的
「中文分词」待办；该路召回通常由向量语义检索补齐。
"""
import json
import logging

from sqlalchemy import text

from app.config.settings import settings
from app.models.schemas import Document, ToolResult
from app.services.storage import db
from app.tools.base import BaseTool

logger = logging.getLogger(__name__)

# SQLite 侧 AND 语义下，返回文档必然命中全部检索词，故覆盖率恒为 1
_SQLITE_MATCH_SCORE = 1.0

# H5 修复：tsquery 元字符转义表。这些字符在 to_tsquery 中是操作符/语法符号，
# 若不转义会被解析为逻辑操作（如 `!` 取反、`|` 或），导致语法错误或逻辑注入。
_TSQUERY_SPECIAL = str.maketrans(
    {
        "\\": "\\\\",
        "'": "\\'",
        "&": "\\&",
        "|": "\\|",
        "!": "\\!",
        "(": "\\(",
        ")": "\\)",
        ":": "\\:",
        "*": "\\*",
        "<": "\\<",
        ">": "\\>",
    }
)


def _escape_tsquery(term: str) -> str:
    """将单个检索词转义为安全的 tsquery 词素。"""
    return term.translate(_TSQUERY_SPECIAL)


def _escape_like(term: str) -> str:
    """L9：转义 LIKE 通配符。

    参数绑定挡住了 SQL 注入，但挡不住通配符语义 —— 用户输入 `%` 会匹配全库、
    `_` 会匹配任意单字符。配合 `ESCAPE '\\'` 使用。
    """
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


class KeywordSearchTool(BaseTool):
    name = "keyword_search"
    description = "关键词精准检索，用于规范编号、设备型号等精确匹配"

    async def execute(self, query: str, top_k: int = 5) -> ToolResult:
        terms = [term for term in (query or "").strip().split() if term]
        if not terms:
            return ToolResult(success=True, data=[])

        try:
            if settings.db_backend == "postgres":
                return self._search_postgres(terms, top_k)
            return self._search_sqlite(terms, top_k)
        except Exception:  # noqa: BLE001
            # M2：内部细节仅入日志，对外返回通用错误
            logger.exception("关键词检索失败 query=%r", query)
            return ToolResult(success=False, data=[], error="检索服务暂不可用，请稍后重试")

    def _search_postgres(self, terms: list[str], top_k: int) -> ToolResult:
        # H5：逐词转义后再用 `&` 连接，防止 tsquery 语法注入
        tsquery = " & ".join(_escape_tsquery(t) for t in terms)
        session = db.get_session()
        try:
            rows = session.execute(
                text("""
                    SELECT id, content, metadata, doc_type,
                           ts_rank(to_tsvector('simple', content),
                                   to_tsquery('simple', :tsquery)) AS score
                    FROM documents
                    WHERE to_tsvector('simple', content) @@ to_tsquery('simple', :tsquery)
                    ORDER BY score DESC
                    LIMIT :top_k
                """),
                {"tsquery": tsquery, "top_k": top_k},
            ).fetchall()
        finally:
            session.close()

        docs = [
            Document(
                id=row._mapping["id"],
                content=row._mapping["content"],
                metadata=row._mapping["metadata"] or {},
                doc_type=row._mapping["doc_type"],
                score=float(row._mapping["score"] or 0.0),
            )
            for row in rows
            if row._mapping["score"] and float(row._mapping["score"]) > 0.0
        ]
        return ToolResult(success=True, data=docs)

    def _search_sqlite(self, terms: list[str], top_k: int) -> ToolResult:
        # 每个词一个 LIKE 条件（AND 语义），参数绑定防注入 + 通配符转义防语义注入
        where = " AND ".join(f"content LIKE :t{i} ESCAPE '\\'" for i in range(len(terms)))
        params = {f"t{i}": f"%{_escape_like(term)}%" for i, term in enumerate(terms)}
        params["top_k"] = top_k

        session = db.get_session()
        try:
            rows = session.execute(
                text(f"""
                    SELECT id, content, metadata, doc_type
                    FROM documents
                    WHERE {where}
                    LIMIT :top_k
                """),
                params,
            ).fetchall()
        finally:
            session.close()

        if not rows:
            return ToolResult(success=True, data=[])

        # SQLite 无相关性排序，统一给命中分（AND 语义下全部词均已命中）
        docs = []
        for row in rows:
            m = row._mapping
            try:
                metadata = json.loads(m["metadata"]) if m["metadata"] else {}
            except (TypeError, ValueError):
                metadata = {}
            docs.append(
                Document(
                    id=m["id"],
                    content=m["content"],
                    metadata=metadata,
                    doc_type=m["doc_type"],
                    score=_SQLITE_MATCH_SCORE,
                )
            )
        return ToolResult(success=True, data=docs)
