# backend/app/core/intent_classifier.py
"""意图分类兜底实现。

主路径 `classify_node` 用 LangChain `with_structured_output`（Pydantic schema）；
当主路径失败（网络 / schema 解析问题）时，这里用「普通 JSON 输出 + 手动解析」
再试一次，作为不同解析方式的兜底，最终失败则返回低置信度（走澄清分支）。
"""
import json
import logging

from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate

from app.core.prompts import INTENT_SYSTEM_PROMPT
from app.models.schemas import IntentResult
from app.services.llm_factory import get_chat_model

logger = logging.getLogger(__name__)

_JSON_PROMPT = (
    INTENT_SYSTEM_PROMPT
    + "\n\n请严格只输出一个 JSON 对象（不要任何额外文字），格式：\n"
    # 注意：JSON 花括号需转义为双花括号，避免被 ChatPromptTemplate 当作模板变量
    '{{"role": "user", "intent_type": "query", "entities": [], "confidence": 0.9}}'
)


class IntentClassifier:
    """意图分类兜底（JSON 文本解析）。"""

    async def classify(self, query: str) -> IntentResult:
        try:
            chain = (
                ChatPromptTemplate.from_messages(
                    [("system", _JSON_PROMPT), ("user", "{query}")]
                )
                | get_chat_model(temperature=0.0)
                | StrOutputParser()
            )
            text = await chain.ainvoke({"query": query})
            data = json.loads(text)
            return IntentResult(
                role=data.get("role", "user"),
                intent_type=data.get("intent_type", "query"),
                entities=data.get("entities", []),
                confidence=float(data.get("confidence", 0.5)),
                raw_query=query,
            )
        except Exception:  # noqa: BLE001
            logger.warning("意图分类兜底失败 query=%s", query, exc_info=True)
            return IntentResult(raw_query=query, confidence=0.0)
