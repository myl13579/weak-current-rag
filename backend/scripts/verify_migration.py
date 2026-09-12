# backend/scripts/verify_migration.py
"""M1/M3 迁移冒烟验证。

不依赖 API Key 与数据库，只验证：
- LangGraph 能否成功编译
- 两条条件边（澄清 / 联网兜底）的路由逻辑
- 上下文格式化与知识路由决策

用法（在 backend 目录下）：
    python scripts/verify_migration.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core import nodes  # noqa: E402
from app.core.graph import rag_graph  # noqa: E402
from app.models.schemas import Document, IntentResult  # noqa: E402


def check(condition: bool, message: str) -> bool:
    print(f"{'PASS' if condition else 'FAIL'}  {message}")
    return condition


def main() -> int:
    ok = True

    # 1. 图可编译
    ok &= check(rag_graph is not None, "LangGraph 状态图编译成功")

    # 2. 条件边 1：低置信度 → 澄清
    low = {"intent": IntentResult(confidence=0.1, raw_query="x")}
    high = {"intent": IntentResult(confidence=0.9, raw_query="x")}
    ok &= check(nodes.route_after_classify(low) == "clarify", "置信度<0.3 → clarify")
    ok &= check(nodes.route_after_classify(high) == "route", "置信度>=0.3 → route")

    # 3. 条件边 2：检索质量不足 → 联网兜底
    ok &= check(
        nodes.route_after_retrieve({"needs_web": True}) == "web_fallback",
        "needs_web=True → web_fallback",
    )
    ok &= check(
        nodes.route_after_retrieve({"needs_web": False}) == "generate",
        "needs_web=False → generate",
    )

    # 4. 上下文格式化
    docs = [
        Document(
            id="1",
            content="六类网线支持 250MHz 带宽",
            metadata={"spec_id": "GB50311"},
        )
    ]
    context, web_context = nodes._format_context(docs, [])
    ok &= check("GB50311" in context and "六类网线" in context, "上下文含规范编号与正文")
    ok &= check(web_context == "", "无网络资料时 web_context 为空")

    # 5. 知识路由决策
    decision = nodes._router.decide(IntentResult(intent_type="query", confidence=0.9))
    ok &= check(decision.search_strategies == ["vector"], "query 意图 → 向量检索")

    print("\n结果:", "全部通过" if ok else "存在失败项")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
