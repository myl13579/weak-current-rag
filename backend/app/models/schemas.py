# backend/app/models/schemas.py
from pydantic import BaseModel


class Document(BaseModel):
    """统一文档模型 - 所有检索来源归一化为此格式"""
    id: str
    content: str
    metadata: dict = {}
    images: list[str] = []
    score: float = 0.0
    doc_type: str = "text"  # text | image | table | mixed


class IntentResult(BaseModel):
    """意图分类结果"""
    role: str = "user"  # user | engineer | designer | manager
    intent_type: str = "query"  # query | compare | operation | clarification
    entities: list[str] = []
    confidence: float = 0.0
    raw_query: str = ""


class RouterDecision(BaseModel):
    """知识路由决策"""
    search_strategies: list[str] = ["vector"]  # vector | keyword | hybrid | image
    weights: dict[str, float] = {"vector": 1.0}
    needs_web_search: bool = False
    priority: int = 0


class ToolResult(BaseModel):
    """统一工具返回值"""
    success: bool
    data: list[Document] = []
    error: str | None = None
