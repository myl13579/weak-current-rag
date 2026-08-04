# backend/app/core/orchestrator.py
import json
from typing import AsyncIterator
from app.core.intent_classifier import IntentClassifier
from app.core.knowledge_router import KnowledgeRouter
from app.core.retriever_agent import RetrieverAgent
from app.core.response_builder import ResponseBuilder
from app.services.llm_service import llm_service


class Orchestrator:
    """核心编排器 - 串联完整问答流程"""

    def __init__(self):
        self.classifier = IntentClassifier()
        self.router = KnowledgeRouter()
        self.retriever = RetrieverAgent()
        self.builder = ResponseBuilder()

    async def answer(self, query: str, user_role: str | None = None) -> dict:
        # 1. 意图分类
        intent = await self.classifier.classify(query)

        # 用户手动选择的角色优先于 LLM 猜测
        if user_role and user_role in ("user", "engineer", "designer", "manager"):
            intent.role = user_role

        # 2. 低置信度 → 澄清
        if intent.confidence < 0.3:
            return {
                "answer": "我没完全理解您的问题，能更具体地描述吗？例如：您是想查询某个规范标准、了解设备参数，还是需要操作指导？",
                "references": [],
                "intent": intent.model_dump(),
            }

        # 3. 路由决策
        decision = self.router.decide(intent)

        # 4. 检索
        docs, needs_web = await self.retriever.retrieve(query, decision)

        # 5. 联网搜索兜底
        web_docs = []
        if needs_web:
            web_docs = await self.retriever.web_fallback(query)

        # 6. 生成回答
        answer = await self.builder.build(query, intent, docs, web_docs)

        # 7. 打标引用
        references = [
            {
                "id": d.id,
                "content": d.content[:300],
                "score": d.score,
                "source": d.metadata.get("source", "local"),
                "title": d.metadata.get("title", ""),
                "filename": d.metadata.get("filename", ""),
            }
            for d in (docs + web_docs)
        ]

        return {
            "answer": answer,
            "references": references,
            "intent": intent.model_dump(),
            "from_web": bool(web_docs),
            "needs_clarification": intent.confidence < 0.3,
        }


    async def stream_answer(self, query: str, user_role: str | None = None) -> AsyncIterator[str]:
        """流式问答，逐 token 产出，最后产出引用元数据"""
        # 1. 意图分类
        intent = await self.classifier.classify(query)

        if user_role and user_role in ("user", "engineer", "designer", "manager"):
            intent.role = user_role

        # 2. 低置信度 → 直接产出一条澄清消息
        if intent.confidence < 0.3:
            yield json.dumps({"event": "done", "answer": "我没完全理解您的问题，能更具体地描述吗？例如：您是想查询某个规范标准、了解设备参数，还是需要操作指导？", "references": [], "from_web": False})
            return

        # 3. 路由决策
        decision = self.router.decide(intent)

        # 4. 检索
        docs, needs_web = await self.retriever.retrieve(query, decision)

        # 5. 联网搜索兜底
        web_docs = []
        if needs_web:
            web_docs = await self.retriever.web_fallback(query)

        # 6. 流式生成回答
        full_text = ""
        async for token in self.builder.build_stream(query, intent, docs, web_docs):
            full_text += token
            yield json.dumps({"event": "token", "data": token})

        # 7. 最后产出引用元数据
        references = [
            {
                "id": d.id,
                "content": d.content[:300],
                "score": d.score,
                "source": d.metadata.get("source", "local"),
                "title": d.metadata.get("title", ""),
                "filename": d.metadata.get("filename", ""),
            }
            for d in (docs + web_docs)
        ]
        yield json.dumps({
            "event": "done",
            "answer": full_text,
            "references": references,
            "from_web": bool(web_docs),
            "needs_clarification": False,
        })


orchestrator = Orchestrator()
