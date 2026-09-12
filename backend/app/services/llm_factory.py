# backend/app/services/llm_factory.py
"""LangChain ChatModel 工厂 —— 统一 LLM 接入，替代手写 httpx 调用。

DeepSeek 兼容 OpenAI 协议，故复用 langchain-openai；Claude 走 langchain-anthropic。
"""
from functools import lru_cache

from langchain_core.language_models.chat_models import BaseChatModel

from app.config.settings import settings


def is_llm_configured() -> bool:
    """就绪检查：必须与 get_chat_model 的 provider 分支保持一致。

    注意不要写成「任一 Key 存在即可」—— 若 LLM_PROVIDER=deepseek 而只配了
    CLAUDE_API_KEY，会通过检查却在真正调用时抛错。
    """
    if settings.llm_provider == "deepseek":
        return bool(settings.deepseek_api_key)
    if settings.llm_provider == "claude":
        return bool(settings.claude_api_key)
    return False


@lru_cache(maxsize=4)
def get_chat_model(temperature: float = 0.3) -> BaseChatModel:
    """按配置返回 LangChain ChatModel（带缓存）。"""
    if settings.llm_provider == "deepseek":
        if not settings.deepseek_api_key:
            raise RuntimeError("DEEPSEEK_API_KEY 未配置，请在 backend/.env 中设置")
        from langchain_openai import ChatOpenAI

        return ChatOpenAI(
            model=settings.deepseek_model,
            base_url="https://api.deepseek.com",
            api_key=settings.deepseek_api_key,
            temperature=temperature,
        )

    if settings.llm_provider == "claude":
        if not settings.claude_api_key:
            raise RuntimeError("CLAUDE_API_KEY 未配置，请在 backend/.env 中设置")
        from langchain_anthropic import ChatAnthropic

        return ChatAnthropic(
            model=settings.claude_model,
            api_key=settings.claude_api_key,
            temperature=temperature,
        )

    raise ValueError(f"不支持的 LLM provider: {settings.llm_provider}")
