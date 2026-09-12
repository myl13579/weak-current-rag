# backend/app/tools/web_search.py
import asyncio
import logging

import httpx
from app.tools.base import BaseTool
from app.models.schemas import Document, ToolResult
from app.config.settings import settings

logger = logging.getLogger(__name__)


class WebSearchTool(BaseTool):
    name = "web_search"
    description = "联网搜索，当知识库未命中时从互联网获取公开资料"

    async def execute(self, query: str, top_k: int = 3) -> ToolResult:
        try:
            provider = settings.web_search_provider
            if provider == "serpapi":
                return await self._serpapi_search(query, top_k)
            elif provider == "bing":
                return await self._bing_search(query, top_k)
            else:  # direct / default — Bing 直接搜索
                return await self._direct_search(query, top_k)
        except Exception:  # noqa: BLE001
            # M2：内部细节仅入日志，对外返回通用错误
            logger.exception("联网搜索失败 query=%r", query)
            return ToolResult(success=False, data=[], error="联网搜索暂不可用，请稍后重试")

    async def _direct_search(self, query: str, top_k: int) -> ToolResult:
        """使用 Bing 直接搜索（免费，无需 API Key，国内可用）"""
        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/120.0.0.0 Safari/537.36"
            ),
        }
        params = {"q": query, "count": top_k, "mkt": "zh-CN"}
        async with httpx.AsyncClient(timeout=15, follow_redirects=True) as client:
            resp = await client.get(
                "https://www.bing.com/search",
                headers=headers,
                params=params,
            )
            resp.raise_for_status()
            # 用 html.parser 解析结果
            import re
            html = resp.text

            # 提取搜索结果项（Bing cn.bing.com 格式）
            docs = []
            # 1) 按 b_algo 块分割
            blocks = re.findall(
                r'<li class="b_algo"[^>]*>(.*?)</li>', html, re.DOTALL,
            )
            for i, block in enumerate(blocks[:top_k]):
                url_m = re.search(r'<a[^>]*href="(https?://[^"]*)"', block)
                title_m = re.search(r'<h2[^>]*>(.*?)</h2>', block, re.DOTALL)
                snippet_m = re.search(r'<p[^>]*>(.*?)</p>', block, re.DOTALL)
                if url_m:
                    docs.append(Document(
                        id=f"web_{i}",
                        content=self._clean_html(
                            snippet_m.group(1) if snippet_m else ""
                        ),
                        metadata={
                            "source": "web",
                            "title": self._clean_html(
                                title_m.group(1) if title_m else ""
                            ),
                            "url": url_m.group(1),
                        },
                        score=1.0 - (i / max(len(blocks), 1)),
                        doc_type="text",
                    ))

            return ToolResult(success=True, data=docs)

    def _clean_html(self, text: str) -> str:
        """清理 HTML 标签和实体"""
        import re
        text = re.sub(r'<[^>]+>', '', text)
        # HTML 实体解码
        text = text.replace('&amp;', '&').replace('&lt;', '<').replace('&gt;', '>')
        text = text.replace('&quot;', '"').replace('&#39;', "'")
        text = text.replace('&ensp;', ' ').replace('&emsp;', ' ')
        text = re.sub(r'&#(\d+);', lambda m: chr(int(m.group(1))), text)
        text = re.sub(r'&#x([0-9a-f]+);', lambda m: chr(int(m.group(1), 16)), text, flags=re.IGNORECASE)
        text = text.replace(' ', ' ').replace(' ', ' ')
        return text.strip()

    async def _serpapi_search(self, query: str, top_k: int) -> ToolResult:
        async with httpx.AsyncClient(timeout=15) as client:
            resp = await client.get(
                "https://serpapi.com/search",
                params={"q": query, "api_key": settings.serpapi_api_key, "num": top_k},
            )
            resp.raise_for_status()
            results = resp.json().get("organic_results", [])
            docs = [
                Document(
                    id=f"web_{i}",
                    content=item.get("snippet", ""),
                    metadata={
                        "source": "web",
                        "title": item.get("title", ""),
                        "url": item.get("link", ""),
                    },
                    score=1.0 - (i / max(len(results), 1)),
                    doc_type="text",
                )
                for i, item in enumerate(results[:top_k])
            ]
            return ToolResult(success=True, data=docs)

    async def _bing_search(self, query: str, top_k: int) -> ToolResult:
        async with httpx.AsyncClient(timeout=15) as client:
            resp = await client.get(
                "https://api.bing.microsoft.com/v7.0/search",
                headers={"Ocp-Apim-Subscription-Key": settings.bing_search_key},
                params={"q": query, "count": top_k},
            )
            resp.raise_for_status()
            results = resp.json().get("webPages", {}).get("value", [])
            docs = [
                Document(
                    id=f"web_{i}",
                    content=item.get("snippet", ""),
                    metadata={
                        "source": "web",
                        "title": item.get("name", ""),
                        "url": item.get("url", ""),
                    },
                    score=1.0 - (i / max(len(results), 1)),
                    doc_type="text",
                )
                for i, item in enumerate(results[:top_k])
            ]
            return ToolResult(success=True, data=docs)
