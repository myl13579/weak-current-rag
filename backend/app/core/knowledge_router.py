# backend/app/core/knowledge_router.py
from app.models.schemas import IntentResult, RouterDecision


class KnowledgeRouter:
    """知识路由 Agent - 根据意图决定检索策略"""

    def decide(self, intent: IntentResult) -> RouterDecision:
        # 低置信度 → 混合检索 + 联网兜底
        if intent.confidence < 0.4:
            return RouterDecision(
                search_strategies=["vector", "keyword"],
                weights={"vector": 0.6, "keyword": 0.4},
                needs_web_search=True,
            )

        # 按意图类型路由
        route_map = {
            "query": RouterDecision(
                search_strategies=["vector"],
                weights={"vector": 1.0},
                needs_web_search=False,
            ),
            "compare": RouterDecision(
                search_strategies=["vector", "keyword"],
                weights={"vector": 0.6, "keyword": 0.4},
                needs_web_search=False,
            ),
            "operation": RouterDecision(
                search_strategies=["keyword", "vector"],
                weights={"keyword": 0.5, "vector": 0.5},
                needs_web_search=False,
            ),
            "clarification": RouterDecision(
                search_strategies=["vector"],
                weights={"vector": 1.0},
                needs_web_search=False,
            ),
        }

        decision = route_map.get(intent.intent_type, route_map["query"])

        # 工程师角色偏好关键词检索（规范编号精确匹配）
        if intent.role == "engineer":
            decision.search_strategies.insert(0, "keyword")

        return decision
