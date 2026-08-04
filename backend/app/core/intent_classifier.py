# backend/app/core/intent_classifier.py
import json
from app.models.schemas import IntentResult
from app.services.llm_service import llm_service

INTENT_CLASSIFIER_PROMPT = """你是一个弱电领域问答系统的意图分析器。
分析用户问题，输出 JSON：
{
  "role": "user|engineer|designer|manager",
  "intent_type": "query|compare|operation|clarification",
  "entities": ["entity1", "entity2"],
  "confidence": 0.0~1.0
}

角色定义：
- user: 普通用户，宽泛提问
- engineer: 施工/安装人员，关注操作细节
- designer: 设计工程师，关注标准和参数
- manager: 项目管理人员，关注成本和管理

意图类型：
- query: 知识查询
- compare: 方案/产品对比
- operation: 操作指导
- clarification: 请求澄清

只返回 JSON，不要额外文字。"""


class IntentClassifier:
    """意图分类 Agent"""

    async def classify(self, query: str) -> IntentResult:
        messages = [
            {"role": "system", "content": INTENT_CLASSIFIER_PROMPT},
            {"role": "user", "content": query},
        ]
        tools = [{
            "type": "function",
            "function": {
                "name": "classify_intent",
                "description": "对用户问题进行意图分类",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "role": {"type": "string", "enum": ["user", "engineer", "designer", "manager"]},
                        "intent_type": {"type": "string", "enum": ["query", "compare", "operation", "clarification"]},
                        "entities": {"type": "array", "items": {"type": "string"}},
                        "confidence": {"type": "number", "minimum": 0, "maximum": 1},
                    },
                    "required": ["role", "intent_type", "entities", "confidence"],
                },
            },
        }]

        try:
            content, tool_call = await llm_service.chat_with_function_call(messages, tools)
            if tool_call:
                args = json.loads(tool_call.get("function", tool_call).get("arguments", "{}"))
                return IntentResult(
                    role=args.get("role", "user"),
                    intent_type=args.get("intent_type", "query"),
                    entities=args.get("entities", []),
                    confidence=args.get("confidence", 0.5),
                    raw_query=query,
                )
            # Fallback: parse text JSON
            result = json.loads(content)
            return IntentResult(**result, raw_query=query)
        except Exception:
            return IntentResult(raw_query=query, confidence=0.0)
