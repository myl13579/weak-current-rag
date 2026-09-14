# backend/app/retrievers/rerank_compressor.py
"""把重排序适配为 LangChain BaseDocumentCompressor。

行为对齐旧实现：
- 配置了 Cohere key  -> 调用 Cross-Encoder 精排，分数替换为 relevance_score(0~1)
- 未配置 Cohere key  -> 保留 EnsembleRetriever 的 RRF 融合顺序，仅截断 top_k
                        （不按原分重排：不同检索器的分数不可比，会破坏融合效果）
"""
import asyncio
import logging
from functools import lru_cache
from typing import Any, Sequence

from langchain_core.documents import Document as LCDocument
from langchain_core.documents.compressor import BaseDocumentCompressor

from app.config.settings import settings
from app.retrievers.tool_retriever import from_lc_document, to_lc_document
from app.tools.reranker import RerankerTool

logger = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def _warn_rerank_disabled() -> None:
    """只告警一次。

    未配置 Cohere 时"重排"名存实亡（仅截断 top_k），这与配置预期不符且
    从结果上看不出来——不告警的话排查会绕远路（代码审查 P2-10）。
    """
    logger.warning(
        "未配置 COHERE_API_KEY：Cross-Encoder 重排未启用，"
        "检索结果仅按融合顺序截断 top_k"
    )


class RerankCompressor(BaseDocumentCompressor):
    """包装 RerankerTool，作为 ContextualCompressionRetriever 的压缩器。"""

    tool: Any = None
    top_k: int = 5

    async def acompress_documents(
        self,
        documents: Sequence[LCDocument],
        query: str,
        callbacks: Any = None,
    ) -> Sequence[LCDocument]:
        if not documents:
            return []

        if settings.cohere_api_key:
            domain_docs = [from_lc_document(d) for d in documents]
            result = await self.tool.execute(query, domain_docs, top_k=self.top_k)
            if result.success:
                return [to_lc_document(d) for d in result.data]
        else:
            _warn_rerank_disabled()

        return list(documents[: self.top_k])

    def compress_documents(
        self,
        documents: Sequence[LCDocument],
        query: str,
        callbacks: Any = None,
    ) -> Sequence[LCDocument]:
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return asyncio.run(
                self.acompress_documents(documents, query, callbacks=callbacks)
            )
        raise RuntimeError("RerankCompressor 处于事件循环中，请使用 acompress_documents()")
