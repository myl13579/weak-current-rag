# backend/app/services/llm_factory.py
"""LangChain ChatModel 工厂 —— 统一 LLM 接入，替代手写 httpx 调用。

DeepSeek 兼容 OpenAI 协议，故复用 langchain-openai；Claude 走 langchain-anthropic。
"""
import importlib.util
from functools import lru_cache

from langchain_core.language_models.chat_models import BaseChatModel

from app.config.settings import settings

# provider -> 承载它的 SDK 包名（get_chat_model 内部按需 import）
_PROVIDER_SDK = {
    "deepseek": "langchain_openai",
    "claude": "langchain_anthropic",
}


def _sdk_available(provider: str) -> bool:
    """SDK 是否能被导入（不实际加载，避免启动期开销）。"""
    module = _PROVIDER_SDK.get(provider)
    if not module:
        return False
    try:
        return importlib.util.find_spec(module) is not None
    except (ImportError, ValueError):
        return False


def is_llm_configured() -> bool:
    """就绪检查：API Key 与对应 provider 的 SDK 都必须可用。

    必须与 get_chat_model 的 provider 分支保持一致。两点注意：
    1. 不要写成「任一 Key 存在即可」—— 若 LLM_PROVIDER=deepseek 而只配了
       CLAUDE_API_KEY，会通过检查却在真正调用时抛错。
    2. 也要检查 SDK 是否可导入 —— 只检查 Key 会漏掉「依赖缺失」这种故障，
       表现为主链路抛 ImportError 但调用方以为 LLM 就绪。
    """
    if settings.llm_provider == "deepseek":
        return bool(settings.deepseek_api_key) and _sdk_available("deepseek")
    if settings.llm_provider == "claude":
        return bool(settings.claude_api_key) and _sdk_available("claude")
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
