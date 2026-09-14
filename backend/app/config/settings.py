import logging
from typing import Optional

from pydantic import model_validator
from pydantic_settings import BaseSettings

logger = logging.getLogger(__name__)

# 默认弱值 —— 仅供开发环境；生产环境（ENVIRONMENT=production）将拒绝启动
DEFAULT_JWT_SECRET = "your-secret-key-change-in-production"
DEFAULT_MINIO_SECRETS = {"minioadmin", "minioadmin123"}


class Settings(BaseSettings):
    # App
    app_name: str = "WeakCurrent RAG"
    debug: bool = False
    environment: str = "development"  # development | production

    # CORS 允许的前端来源。默认值对应本地 Vite dev server；
    # 前后端分域名部署时必须通过环境变量覆盖（原实现硬编码在 main.py，P3-14）
    cors_origins: list[str] = ["http://localhost:5173"]

    # 数据库后端：sqlite（零依赖默认）| postgres
    db_backend: str = "sqlite"
    sqlite_path: str = "./data/rag.db"

    # 数据库连接（仅 db_backend=postgres 时生效）
    database_url: str = "postgresql://user:password@localhost:5432/dbname"

    # 对象存储后端：local（零依赖默认）| minio
    storage_backend: str = "local"
    local_storage_dir: str = "./data/blobs"

    # MinIO（仅 storage_backend=minio 时生效）
    minio_endpoint: str = "localhost:9000"
    minio_access_key: str = "minioadmin"
    minio_secret_key: str = "minioadmin123"
    minio_bucket: str = "rag-docs"

    # LLM
    llm_provider: str = "deepseek"  # deepseek | claude
    deepseek_api_key: Optional[str] = None
    deepseek_model: str = "deepseek-chat"
    claude_api_key: Optional[str] = None
    claude_model: str = "claude-sonnet-4-20250514"

    # Reranker
    cohere_api_key: Optional[str] = None
    reranker_model: str = "rerank-multilingual-v3.0"

    # Embedding
    embedding_provider: str = "local"  # local | openai
    embedding_api_key: Optional[str] = None
    embedding_model: str = "text-embedding-3-small"

    # Web Search
    web_search_provider: str = "direct"  # direct | serpapi | bing
    serpapi_api_key: Optional[str] = None
    bing_search_key: Optional[str] = None

    # Security
    jwt_secret_key: str = DEFAULT_JWT_SECRET
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 30

    # S6：令牌主体与角色是否回查数据库（None = 默认开启，含开发环境）
    verify_role_against_db: bool | None = None

    # 限流（H4）：内存滑动窗口，登录用户/IP 双维度
    rate_limit_enabled: bool = True
    rate_limit_requests: int = 20
    rate_limit_window_seconds: int = 60

    # 入参上限（S8）：防止超长输入放大 LLM 成本与存储占用
    max_query_chars: int = 2000
    max_session_messages: int = 400
    # 单条会话消息的字符上限（会话保存时逐条校验）
    max_message_chars: int = 50000

    # 对话记忆（F20）：LangGraph checkpointer 的 SQLite 持久化路径
    checkpoint_db_path: str = "./data/checkpoints.db"

    # RAG
    chunk_size: int = 1024
    chunk_overlap: int = 128
    top_k: int = 5
    drop_threshold: float = 0.35
    # L5：意图置信度阈值（低于此值走澄清；路由层用同一常量，避免出现"既不澄清
    # 又强制联网"的中间地带）
    low_confidence_threshold: float = 0.3

    @property
    def is_production(self) -> bool:
        return self.environment.strip().lower() == "production"

    @property
    def should_verify_role_against_db(self) -> bool:
        """特权端点是否回查数据库校验主体与角色，**默认开启（含开发环境）**。

        只凭令牌里的 `role` 声明授权时，角色变更在令牌有效期内（默认 30 分钟）
        不生效：被降级的管理员仍能通过 `require_role("admin")` 上传/删除知识库，
        改密也不会吊销旧令牌。原实现按 `is_production` 决定，等价于「开发环境
        完全不校验」，使该缺陷在本地/演示部署下必然存在。

        代价是每个特权请求多一次 `users` 主键查询（SQLite/PG 均可忽略）。
        仅当需要签发「不存在的 sub」的联调令牌时，才显式设
        `VERIFY_ROLE_AGAINST_DB=false` 关闭。
        """
        if self.verify_role_against_db is not None:
            return self.verify_role_against_db
        return True

    @property
    def sqlalchemy_url(self) -> str:
        """按后端选择连接串；sqlite 时为本地文件（零外部依赖）。"""
        if self.db_backend == "sqlite":
            return f"sqlite:///{self.sqlite_path}"
        return self.database_url

    @model_validator(mode="after")
    def _validate_security(self):
        """C1/C4：生产环境拒绝弱密钥与弱凭证；开发环境仅告警（不阻塞启动）。"""
        insecure: list[str] = []
        if self.jwt_secret_key == DEFAULT_JWT_SECRET or len(self.jwt_secret_key) < 32:
            insecure.append("JWT_SECRET_KEY 为默认值或长度不足 32 字符")
        if self.db_backend == "postgres" and "user:password@" in self.database_url:
            insecure.append("DATABASE_URL 仍为默认弱凭证")
        if (
            self.storage_backend == "minio"
            and self.minio_secret_key in DEFAULT_MINIO_SECRETS
        ):
            insecure.append("MINIO_SECRET_KEY 仍为默认弱凭证")

        if insecure:
            if self.is_production:
                raise ValueError(
                    "生产环境安全配置校验失败：\n- " + "\n- ".join(insecure)
                )
            logger.warning(
                "安全提示（开发环境，不阻塞）：%s。"
                "生产部署前必须修正并设置 ENVIRONMENT=production",
                "；".join(insecure),
            )
        return self

    model_config = {"env_file": ".env", "env_file_encoding": "utf-8"}


settings = Settings()
