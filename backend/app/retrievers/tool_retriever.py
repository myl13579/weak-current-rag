# backend/app/retrievers/tool_retriever.py
"""把现有检索工具适配为 LangChain BaseRetriever。

设计说明：不直接改用 langchain-postgres 的 PGVector —— 现有 documents 表
（id / content / metadata / doc_type / embedding）与 PGVector 期望的 schema 不兼容，
包装既有 SQL 工具可零成本复用已验证的检索逻辑。
"""
import asyncio
from typing import Any

from langchain_core.callbacks import (
    AsyncCallbackManagerForRetrieverRun,
    CallbackManagerForRetrieverRun,
)
from langchain_core.documents import Document as LCDocument
from langchain_core.retrievers import BaseRetriever

from app.models.schemas import Document

_ID_KEY = "id"
_SCORE_KEY = "score"
_DOC_TYPE_KEY = "doc_type"
# 标注结果来自哪条检索路径：融合后仍需区分，才能只按可比的分数做质量判定
RETRIEVER_KEY = "retriever"


def to_lc_document(doc: Document) -> LCDocument:
    """域 Document -> LangChain Document，保留 id/score/doc_type。"""
    return LCDocument(
        page_content=doc.content,
        metadata={
            **doc.metadata,
            _ID_KEY: doc.id,
            _SCORE_KEY: doc.score,
            _DOC_TYPE_KEY: doc.doc_type,
        },
    )


def from_lc_document(doc: LCDocument) -> Document:
    """LangChain Document -> 域 Document（还原 API 响应所需字段）。"""
    metadata = dict(doc.metadata)
    doc_id = str(metadata.pop(_ID_KEY, ""))
    score = float(metadata.pop(_SCORE_KEY, 0.0) or 0.0)
    doc_type = str(metadata.pop(_DOC_TYPE_KEY, "text"))
    return Document(
        id=doc_id,
        content=doc.page_content,
        metadata=metadata,
        score=score,
        doc_type=doc_type,
    )


class ToolRetriever(BaseRetriever):
    """包装既有 BaseTool（vector_search / keyword_search）为 LangChain 检索器。"""

    # 用 Any 承载工具实例：BaseTool 是 ABC，非 pydantic 模型
    tool: Any = None
    k: int = 5
    # 策略名（vector / keyword），用于在融合结果上标注来源
    name: str = ""

    def _get_relevant_documents(
        self, query: str, *, run_manager: CallbackManagerForRetrieverRun
    ) -> list[LCDocument]:
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return asyncio.run(
                self._aget_relevant_documents(query, run_manager=run_manager)
            )
        raise RuntimeError("ToolRetriever 处于事件循环中，请使用 ainvoke()")

    async def _aget_relevant_documents(
        self, query: str, *, run_manager: AsyncCallbackManagerForRetrieverRun
    ) -> list[LCDocument]:
        result = await self.tool.execute(query, top_k=self.k)
        if not result.success:
            return []
        docs = []
        for item in result.data:
            lc_doc = to_lc_document(item)
            lc_doc.metadata[RETRIEVER_KEY] = self.name
            docs.append(lc_doc)
        return docs
