# backend/app/core/response_builder.py
from typing import AsyncIterator
from app.models.schemas import IntentResult, Document
from app.services.llm_service import llm_service

ROLE_PROMPTS = {
    "user": "用通俗易懂的语言解释，适合普通用户理解。",
    "engineer": "提供具体操作步骤、注意事项、工艺要求。多用结构化列表和步骤编号。",
    "designer": "引用规范编号、技术参数、计算公式。保持专业性和精确性。",
    "manager": "总结要点，列出预算、工期、材料等管理维度信息。",
}


class ResponseBuilder:
    """响应生成 Agent - 整合检索结果生成最终回答"""

    async def build(
        self, query: str, intent: IntentResult,
        docs: list[Document], web_docs: list[Document],
    ) -> str:
        # 构建检索上下文
        context_parts = []
        for i, doc in enumerate(docs):
            source = doc.metadata.get("source", "本地知识库")
            title = doc.metadata.get("title", "")
            spec_id = doc.metadata.get("spec_id", "")
            ref = f"[{spec_id}]" if spec_id else f"[来源:{source}]"
            if title:
                context_parts.append(f"## 参考片段 {i+1} {ref}\n标题: {title}\n{doc.content}")
            else:
                context_parts.append(f"## 参考片段 {i+1} {ref}\n{doc.content}")

        web_context = ""
        if web_docs:
            web_parts = []
            for i, doc in enumerate(web_docs):
                title = doc.metadata.get("title", "网络资料")
                url = doc.metadata.get("url", "")
                web_parts.append(
                    f"## 网络资料 {i+1}: {title}\n{doc.content}\n来源: {url}"
                )
            web_context = "\n\n---\n\n以下为网络搜索结果补充：\n" + "\n\n".join(web_parts)

        context = "\n\n".join(context_parts)
        role_prompt = ROLE_PROMPTS.get(intent.role, ROLE_PROMPTS["user"])

        system_prompt = f"""你是弱电领域智能助手。回答时遵循：
1. 优先使用本地知识库内容回答
2. 引用来源（规范编号/章节）
3. {role_prompt}
4. 如果引用了网络资料，明确标注"以下内容来自网络搜索"
5. 不确定的内容要如实说明
6. 用中文回答"""

        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": f"基于以下资料回答问题：\n\n{context}\n\n{web_context}\n\n问题：{query}"},
        ]

        response = await llm_service.chat(messages, stream=False)
        if llm_service.provider == "deepseek":
            return response["choices"][0]["message"]["content"]
        return response["content"][0]["text"]

    async def build_stream(
        self, query: str, intent: IntentResult,
        docs: list[Document], web_docs: list[Document],
    ) -> AsyncIterator[str]:
        """流式生成回答，逐 token 产出"""
        # 构建上下文（同 build 方法）
        context_parts = []
        for i, doc in enumerate(docs):
            source = doc.metadata.get("source", "本地知识库")
            title = doc.metadata.get("title", "")
            spec_id = doc.metadata.get("spec_id", "")
            ref = f"[{spec_id}]" if spec_id else f"[来源:{source}]"
            if title:
                context_parts.append(f"## 参考片段 {i+1} {ref}\n标题: {title}\n{doc.content}")
            else:
                context_parts.append(f"## 参考片段 {i+1} {ref}\n{doc.content}")

        web_context = ""
        if web_docs:
            web_parts = []
            for i, doc in enumerate(web_docs):
                title = doc.metadata.get("title", "网络资料")
                url = doc.metadata.get("url", "")
                web_parts.append(f"## 网络资料 {i+1}: {title}\n{doc.content}\n来源: {url}")
            web_context = "\n\n---\n\n以下为网络搜索结果补充：\n" + "\n\n".join(web_parts)

        context = "\n\n".join(context_parts)
        role_prompt = ROLE_PROMPTS.get(intent.role, ROLE_PROMPTS["user"])

        system_prompt = f"""你是弱电领域智能助手。回答时遵循：
1. 优先使用本地知识库内容回答
2. 引用来源（规范编号/章节）
3. {role_prompt}
4. 如果引用了网络资料，明确标注"以下内容来自网络搜索"
5. 不确定的内容要如实说明
6. 用中文回答"""

        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": f"基于以下资料回答问题：\n\n{context}\n\n{web_context}\n\n问题：{query}"},
        ]

        # 流式调用 LLM
        stream = llm_service.chat(messages, stream=True)
        if llm_service.provider == "deepseek":
            async for chunk in await stream:
                import json
                try:
                    data = json.loads(chunk)
                    delta = data.get("choices", [{}])[0].get("delta", {})
                    token = delta.get("content", "")
                    if token:
                        yield token
                except json.JSONDecodeError:
                    continue
        else:
            raise NotImplementedError("Claude streaming not yet implemented")
