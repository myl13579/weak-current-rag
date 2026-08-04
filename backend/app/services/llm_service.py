# backend/app/services/llm_service.py
import httpx
from typing import AsyncIterator, Any
from app.config.settings import settings


class LLMService:
    """LLM API 封装，支持 DeepSeek 和 Claude 切换"""

    def __init__(self):
        self.provider = settings.llm_provider

    async def _call_deepseek_nonstream(
        self, messages: list[dict], tools: list[dict] | None = None,
    ) -> dict:
        headers = {
            "Authorization": f"Bearer {settings.deepseek_api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": settings.deepseek_model,
            "messages": messages,
            "stream": False,
        }
        if tools:
            payload["tools"] = tools

        async with httpx.AsyncClient(timeout=60) as client:
            resp = await client.post(
                "https://api.deepseek.com/chat/completions",
                headers=headers, json=payload,
            )
            resp.raise_for_status()
            return resp.json()

    async def _call_deepseek_stream(
        self, messages: list[dict], tools: list[dict] | None = None,
    ) -> AsyncIterator[str]:
        headers = {
            "Authorization": f"Bearer {settings.deepseek_api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": settings.deepseek_model,
            "messages": messages,
            "stream": True,
        }
        if tools:
            payload["tools"] = tools

        async with httpx.AsyncClient(timeout=60) as client:
            async with client.stream(
                "POST", "https://api.deepseek.com/chat/completions",
                headers=headers, json=payload,
            ) as resp:
                resp.raise_for_status()
                async for line in resp.aiter_lines():
                    if line.startswith("data: ") and line != "data: [DONE]":
                        yield line[6:]

    async def _call_claude_nonstream(self, messages: list[dict]) -> dict:
        headers = {
            "x-api-key": settings.claude_api_key,
            "anthropic-version": "2023-06-01",
            "Content-Type": "application/json",
        }
        payload: dict[str, Any] = {
            "model": settings.claude_model,
            "messages": messages,
            "max_tokens": 4096,
        }
        async with httpx.AsyncClient(timeout=60) as client:
            resp = await client.post(
                "https://api.anthropic.com/v1/messages",
                headers=headers, json=payload,
            )
            resp.raise_for_status()
            return resp.json()

    async def chat(
        self, messages: list[dict], stream: bool = False,
        tools: list[dict] | None = None,
    ) -> dict | AsyncIterator[str]:
        if self.provider == "deepseek":
            if stream:
                return self._call_deepseek_stream(messages, tools=tools)
            return await self._call_deepseek_nonstream(messages, tools=tools)
        elif self.provider == "claude":
            if stream:
                raise NotImplementedError("Claude streaming not yet implemented")
            return await self._call_claude_nonstream(messages)
        raise ValueError(f"Unsupported LLM provider: {self.provider}")

    async def chat_with_function_call(
        self, messages: list[dict], tools: list[dict],
    ) -> tuple[str, dict | None]:
        """非流式调用 Function Calling，返回 (content, tool_call)"""
        result = await self.chat(messages, stream=False, tools=tools)
        if self.provider == "deepseek":
            choice = result["choices"][0]
            if tool_calls := choice.get("message", {}).get("tool_calls"):
                return choice["message"].get("content", "") or "", tool_calls[0]
            return choice["message"].get("content", "") or "", None
        return "", None


llm_service = LLMService()
