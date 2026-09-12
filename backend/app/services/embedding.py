# backend/app/services/embedding.py
import os
import asyncio
from app.config.settings import settings

# HuggingFace 国内镜像（网络受限环境）
os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")
# Windows 下 huggingface_hub 创建符号链接常因权限不足失败，且不会自动回退为复制，
# 导致 snapshots 目录为空、模型加载报 NoSuchFile。强制按复制方式落盘。
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS", "1")
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")


class EmbeddingService:
    """文本 Embedding 服务
    默认使用本地模型（BGE-small-zh-v1.5），无需任何 API Key
    向量维度: 512
    首次使用时会自动下载模型（~33MB），后续复用缓存
    """

    EMBEDDING_DIM = 512  # BGE-small-zh-v1.5 输出维度

    def __init__(self):
        self.provider = settings.embedding_provider
        self._model = None

    def _get_local_model(self):
        if self._model is None:
            try:
                from fastembed import TextEmbedding
                self._model = TextEmbedding(
                    model_name="BAAI/bge-small-zh-v1.5",
                    max_length=512,
                )
            except ImportError:
                raise ImportError(
                    "fastembed 未安装，执行: pip install fastembed"
                )
        return self._model

    def _embed_texts_sync(self, texts: list[str]) -> list[list[float]]:
        """同步批量向量化（本地模型）"""
        model = self._get_local_model()
        embeddings = list(model.embed(texts))
        return [emb.tolist() for emb in embeddings]

    async def embed_texts(self, texts: list[str]) -> list[list[float]]:
        """批量文本向量化（异步接口）"""
        if self.provider == "local":
            loop = asyncio.get_event_loop()
            return await loop.run_in_executor(None, self._embed_texts_sync, texts)
        else:
            return await self._embed_openai(texts)

    async def embed_text(self, text: str) -> list[float]:
        result = await self.embed_texts([text])
        return result[0] if result else []

    async def _embed_openai(self, texts: list[str]) -> list[list[float]]:
        import httpx
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.post(
                "https://api.openai.com/v1/embeddings",
                headers={"Authorization": f"Bearer {settings.embedding_api_key}"},
                json={"input": texts, "model": settings.embedding_model},
            )
            resp.raise_for_status()
            data = resp.json()
            return [item["embedding"] for item in data["data"]]


embedding_service = EmbeddingService()
