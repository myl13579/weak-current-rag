from pydantic_settings import BaseSettings
from typing import Optional


class Settings(BaseSettings):
    # App
    app_name: str = "WeakCurrent RAG"
    debug: bool = False

    # Database
    database_url: str = "postgresql://user:password@localhost:5432/dbname"

    # MinIO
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
    jwt_secret_key: str = "your-secret-key-change-in-production"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 30

    # RAG
    chunk_size: int = 1024
    chunk_overlap: int = 128
    top_k: int = 5
    drop_threshold: float = 0.35

    model_config = {"env_file": ".env", "env_file_encoding": "utf-8"}


settings = Settings()
