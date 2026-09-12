# backend/app/services/storage.py
import boto3
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from app.config.settings import settings


class DatabaseManager:
    """管理 PostgreSQL + PGVector 连接（懒加载）"""

    def __init__(self):
        self._engine = None
        self._session_factory = None

    def _get_session_factory(self):
        if self._session_factory is None:
            self._engine = create_engine(settings.database_url, pool_pre_ping=True)
            self._session_factory = sessionmaker(bind=self._engine)
        return self._session_factory

    def get_session(self):
        return self._get_session_factory()()

    def init_vector_extension(self):
        with self.get_session() as session:
            session.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
            session.commit()

    def ensure_tables(self):
        with self.get_session() as session:
            session.execute(text("""
                CREATE TABLE IF NOT EXISTS documents (
                    id VARCHAR(64) PRIMARY KEY,
                    content TEXT NOT NULL,
                    metadata JSONB DEFAULT '{}',
                    doc_type VARCHAR(16) DEFAULT 'text',
                    embedding vector(512),
                    created_at TIMESTAMP DEFAULT NOW()
                );
                CREATE INDEX IF NOT EXISTS idx_documents_embedding
                    ON documents USING ivfflat (embedding vector_cosine_ops)
                    WITH (lists = 100);
            """))
            session.execute(text("""
                CREATE TABLE IF NOT EXISTS chat_sessions (
                    id VARCHAR(64) PRIMARY KEY,
                    title VARCHAR(255),
                    messages JSONB DEFAULT '[]',
                    created_at TIMESTAMP DEFAULT NOW(),
                    updated_at TIMESTAMP DEFAULT NOW()
                );
            """))
            # M5：用户 / 提示词 / 行为日志，以及给 chat_sessions 补 user_id
            session.execute(text("""
                CREATE TABLE IF NOT EXISTS users (
                    id VARCHAR(64) PRIMARY KEY,
                    username VARCHAR(64) UNIQUE NOT NULL,
                    password_hash VARCHAR(255) NOT NULL,
                    role VARCHAR(16) NOT NULL DEFAULT 'user',
                    nickname VARCHAR(64),
                    avatar_key VARCHAR(255),
                    created_at TIMESTAMP DEFAULT NOW()
                );
                CREATE INDEX IF NOT EXISTS idx_users_username ON users (username);

                ALTER TABLE chat_sessions ADD COLUMN IF NOT EXISTS user_id VARCHAR(64);
                CREATE INDEX IF NOT EXISTS idx_chat_sessions_user
                    ON chat_sessions (user_id, updated_at DESC);

                CREATE TABLE IF NOT EXISTS system_prompts (
                    key VARCHAR(64) PRIMARY KEY,
                    content TEXT NOT NULL,
                    version INTEGER NOT NULL DEFAULT 1,
                    updated_by VARCHAR(64),
                    updated_at TIMESTAMP DEFAULT NOW()
                );

                CREATE TABLE IF NOT EXISTS user_behavior_logs (
                    id BIGSERIAL PRIMARY KEY,
                    user_id VARCHAR(64),
                    action VARCHAR(32) NOT NULL,
                    detail JSONB DEFAULT '{}',
                    ip VARCHAR(64),
                    created_at TIMESTAMP DEFAULT NOW()
                );
                CREATE INDEX IF NOT EXISTS idx_behavior_user
                    ON user_behavior_logs (user_id, created_at DESC);
            """))
            session.commit()


class MinioStorage:
    """管理 MinIO 对象存储（懒加载）"""

    def __init__(self):
        self._client = None
        self._bucket_ready = False

    def _get_client(self):
        if self._client is None:
            self._client = boto3.client(
                "s3",
                endpoint_url=f"http://{settings.minio_endpoint}",
                aws_access_key_id=settings.minio_access_key,
                aws_secret_access_key=settings.minio_secret_key,
            )
        return self._client

    def _ensure_bucket(self):
        if not self._bucket_ready:
            client = self._get_client()
            buckets = [b["Name"] for b in client.list_buckets().get("Buckets", [])]
            if settings.minio_bucket not in buckets:
                client.create_bucket(Bucket=settings.minio_bucket)
            self._bucket_ready = True

    def upload_file(self, key: str, file_path: str):
        self._ensure_bucket()
        self._get_client().upload_file(file_path, settings.minio_bucket, key)

    def get_presigned_url(self, key: str, expires: int = 3600) -> str:
        self._ensure_bucket()
        return self._get_client().generate_presigned_url(
            "get_object",
            Params={"Bucket": settings.minio_bucket, "Key": key},
            ExpiresIn=expires,
        )


db = DatabaseManager()
storage = MinioStorage()
