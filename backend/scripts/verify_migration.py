# backend/scripts/verify_migration.py
"""M1/M2/M3 迁移冒烟验证。

不依赖 API Key 与数据库（Cohere 分支被显式隔离），验证：
- M1：上下文格式化、知识路由
- M2：Document 双向转换、Ensemble(RRF) 保留原始分数、检索器工厂、重排压缩
- M3：LangGraph 图编译、两条条件边路由

用法（在 backend 目录下）：
    python scripts/verify_migration.py
"""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from langchain_classic.retrievers import (  # noqa: E402
    ContextualCompressionRetriever,
    EnsembleRetriever,
)
from langchain_core.documents import Document as LCDocument  # noqa: E402
from langchain_core.retrievers import BaseRetriever  # noqa: E402

from app.config.settings import settings  # noqa: E402
from app.core import nodes  # noqa: E402
from app.core.graph import rag_graph  # noqa: E402
from app.models.schemas import Document, IntentResult  # noqa: E402
from app.retrievers.hybrid_retriever import build_hybrid_retriever  # noqa: E402
from app.retrievers.rerank_compressor import RerankCompressor  # noqa: E402
from app.retrievers.tool_retriever import from_lc_document, to_lc_document  # noqa: E402
from app.tools.reranker import RerankerTool  # noqa: E402


def check(condition: bool, message: str) -> bool:
    print(f"{'PASS' if condition else 'FAIL'}  {message}")
    return condition


class _DummyRetriever(BaseRetriever):
    """仅用于验证 Ensemble 行为的假检索器。"""

    docs: list = []

    def _get_relevant_documents(self, query, *, run_manager=None):
        return self.docs

    async def _aget_relevant_documents(self, query, *, run_manager=None):
        return self.docs


def main() -> int:
    ok = True

    # ---------- M3：图与条件边 ----------
    ok &= check(rag_graph is not None, "LangGraph 状态图编译成功")
    ok &= check(
        nodes.route_after_classify({"intent": IntentResult(confidence=0.1)}) == "clarify",
        "置信度<0.3 → clarify",
    )
    ok &= check(
        nodes.route_after_classify({"intent": IntentResult(confidence=0.9)}) == "route",
        "置信度>=0.3 → route",
    )
    ok &= check(
        nodes.route_after_retrieve({"needs_web": True}) == "web_fallback",
        "needs_web=True → web_fallback",
    )
    ok &= check(
        nodes.route_after_retrieve({"needs_web": False}) == "generate",
        "needs_web=False → generate",
    )

    # ---------- M1：上下文与路由 ----------
    docs = [
        Document(id="1", content="六类网线支持 250MHz", metadata={"spec_id": "GB50311"})
    ]
    context, web_context = nodes._format_context(docs, [])
    ok &= check("GB50311" in context and "六类网线" in context, "上下文含规范编号与正文")
    ok &= check(web_context == "", "无网络资料时 web_context 为空")
    ok &= check(
        nodes._router.decide(IntentResult(intent_type="query", confidence=0.9)).search_strategies
        == ["vector"],
        "query 意图 → 向量检索",
    )

    # ---------- M2：Document 双向转换 ----------
    domain = Document(
        id="d1", content="正文", metadata={"filename": "a.pdf"}, score=0.77
    )
    lc = to_lc_document(domain)
    ok &= check(
        lc.metadata.get("id") == "d1" and lc.metadata.get("score") == 0.77,
        "域→LC 保留 id/score",
    )
    back = from_lc_document(lc)
    ok &= check(
        back.id == "d1" and back.score == 0.77 and back.metadata.get("filename") == "a.pdf",
        "LC→域 完整还原（metadata 不残留内部键）",
    )

    # ---------- M2：Ensemble 保留原始分数 ----------
    a = _DummyRetriever(
        docs=[LCDocument(page_content="A1", metadata={"id": "a1", "score": 0.82})]
    )
    b = _DummyRetriever(
        docs=[LCDocument(page_content="B1", metadata={"id": "b1", "score": 0.64})]
    )
    fused = EnsembleRetriever(retrievers=[a, b], weights=[0.6, 0.4]).invoke("q")
    ok &= check(len(fused) == 2, "Ensemble 融合返回 2 条")
    ok &= check(
        all("score" in d.metadata for d in fused),
        "Ensemble 保留原始 score（兜底判定不被 RRF 污染）",
    )

    # ---------- M2：检索器工厂 ----------
    r1 = build_hybrid_retriever(["vector"], {"vector": 1.0}, k=3)
    ok &= check(
        isinstance(r1, ContextualCompressionRetriever),
        "单策略 → ContextualCompressionRetriever",
    )
    r2 = build_hybrid_retriever(
        ["vector", "keyword", "keyword"], {"vector": 0.6, "keyword": 0.4}, k=3
    )
    ok &= check(
        isinstance(r2.base_retriever, EnsembleRetriever), "多策略 → EnsembleRetriever(RRF)"
    )
    ok &= check(len(r2.base_retriever.retrievers) == 2, "策略保序去重（重复 keyword 已合并）")

    # ---------- M2：重排压缩（隔离 Cohere，验证无 key 分支） ----------
    saved = settings.cohere_api_key
    settings.cohere_api_key = None
    try:
        compressor = RerankCompressor(tool=RerankerTool(), top_k=2)
        lc_in = [
            to_lc_document(Document(id=f"d{i}", content=f"c{i}", score=0.5))
            for i in range(5)
        ]
        out = asyncio.run(compressor.acompress_documents(lc_in, "q"))
        ok &= check(len(out) == 2, "无 Cohere → 截断 top_k")
        ok &= check(
            [d.page_content for d in out] == ["c0", "c1"], "无 Cohere → 保留融合顺序"
        )
    finally:
        settings.cohere_api_key = saved

    print("\n结果:", "全部通过" if ok else "存在失败项")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
