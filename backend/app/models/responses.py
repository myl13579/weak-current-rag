"""API 响应模型 —— 每个对外端点的出参唯一定义（P2-1 修复）。

存在意义：
1. 端点用 `response_model=` 声明出参后，FastAPI 会按模型过滤/校验响应，
   内部字段（如上传路径 `metadata["source"]`）不会再被无意带出。
2. `/docs` 的 OpenAPI schema 才有真实响应结构，前端类型可据此对齐，
   字段改名/漏字段会被校验直接拦下，而不是靠人工比对（P2-2 的根因）。
3. 与 `schemas.py` 分开：那边是图内部流转的领域模型，这边是对外契约，
   两者演进节奏不同，混在一起容易让内部改动泄漏到接口。

约定：所有时间字段统一为字符串，含义与格式由各端点文档说明。
"""
from typing import Literal

from pydantic import BaseModel, Field

# --------------------------- 通用 ---------------------------


class HealthResponse(BaseModel):
    status: str
    version: str


# --------------------------- 问答 ---------------------------


class ReferenceItem(BaseModel):
    """回答引用项。

    刻意**不包含** `metadata` 与内部存储路径：`metadata["source"]` 是
    `uploads/<uuid>.<ext>` 这类服务器内部路径，暴露给客户端既无用处，
    又与前端的来源标签语义冲突（见代码审查 P1-1）。
    """

    id: str
    content: str
    score: float
    source: Literal["local", "web"] = "local"
    title: str = ""
    filename: str = ""


class IntentInfo(BaseModel):
    """意图分类结果（非流式接口返回，流式链路的 done 帧同构）。"""

    role: str = "user"
    intent_type: str = "query"
    entities: list[str] = Field(default_factory=list)
    confidence: float = 0.0


class ChatAnswerResponse(BaseModel):
    answer: str
    references: list[ReferenceItem] = Field(default_factory=list)
    intent: IntentInfo | None = None
    from_web: bool = False
    needs_clarification: bool = False


# --------------------------- 认证 / 用户 ---------------------------


class UserPublic(BaseModel):
    """用户对外信息：永不包含 password_hash。"""

    id: str
    username: str
    role: str
    nickname: str | None = None
    avatar_key: str | None = None


class TokenResponse(BaseModel):
    token: str
    user: UserPublic


class AvatarUploadResponse(BaseModel):
    avatar_key: str


# --------------------------- 会话 ---------------------------


class SessionSummary(BaseModel):
    id: str
    title: str
    session_type: str
    message_count: int
    created_at: str
    updated_at: str


class SessionListResponse(BaseModel):
    sessions: list[SessionSummary]


class SessionDetail(BaseModel):
    id: str
    title: str
    session_type: str
    messages: list[dict] = Field(default_factory=list)
    created_at: str
    updated_at: str


class SessionSavedResponse(BaseModel):
    status: str
    id: str


class SessionDeletedResponse(BaseModel):
    status: str
    id: str


# --------------------------- 知识库 ---------------------------


class KnowledgeUploadResponse(BaseModel):
    status: str
    chunks: int
    replaced_chunks: int
    filename: str
    strategy: str
    # 被替换掉的旧版本物理文件清理数量（0 表示本次无旧文件或无需清理）
    files_cleaned: int = 0


class KnowledgeDocumentItem(BaseModel):
    filename: str | None = None
    chunks: int
    updated_at: str


class KnowledgeListResponse(BaseModel):
    documents: list[KnowledgeDocumentItem]


class KnowledgeDeleteResponse(BaseModel):
    status: str
    filename: str
    files_cleaned: int


# --------------------------- 管理端 ---------------------------


class AdminUserItem(BaseModel):
    id: str
    username: str
    role: str
    nickname: str | None = None
    created_at: str
    session_count: int


class AdminUserListResponse(BaseModel):
    users: list[AdminUserItem]


class BehaviorLogItem(BaseModel):
    id: int
    user_id: str | None = None
    action: str
    detail: dict = Field(default_factory=dict)
    ip: str | None = None
    created_at: str


class BehaviorLogListResponse(BaseModel):
    logs: list[BehaviorLogItem]


class PromptInfo(BaseModel):
    """单个提示词的完整状态。

    `update` / `rollback` / `reset` 与 `list` 的元素同构，避免同一资源在不同
    动作下返回不同字段集（P2-2c）。
    """

    key: str
    content: str
    default_content: str | None = None
    version: int
    updated_by: str | None = None
    updated_at: str | None = None
    is_overridden: bool


class PromptListResponse(BaseModel):
    prompts: list[PromptInfo]


class PromptHistoryItem(BaseModel):
    version: int
    content: str
    updated_by: str | None = None
    created_at: str


class PromptHistoryResponse(BaseModel):
    history: list[PromptHistoryItem]


class AdminConversationSummary(BaseModel):
    id: str
    user_id: str | None = None
    username: str | None = None
    title: str
    session_type: str
    message_count: int
    created_at: str
    updated_at: str


class AdminConversationListResponse(BaseModel):
    conversations: list[AdminConversationSummary]


class AdminConversationDetail(AdminConversationSummary):
    messages: list[dict] = Field(default_factory=list)


class ConversationSummaryResponse(BaseModel):
    session_id: str
    summary: str
