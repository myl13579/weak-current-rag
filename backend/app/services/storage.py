# backend/app/services/storage.py
"""存储层：数据库（SQLite 零依赖 / PostgreSQL 生产）与对象存储（本地 / MinIO）。

设计目标：默认配置零外部依赖 —— SQLite + 本地文件系统，
`pip install` 后即可运行；通过 DB_BACKEND / STORAGE_BACKEND 切回生产配置。

注意：建表语句按方言分成两份显式清单，避免用字符串替换拼接 DDL（易错且难读）。
"""
import logging
import shutil
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app.config.settings import settings

logger = logging.getLogger(__name__)


def to_iso(value) -> str:
    """把数据库时间字段序列化为 ISO 8601（UTC，`Z` 结尾）。

    SQLite 的 `CURRENT_TIMESTAMP` 产出 `2026-09-14 01:00:00`（空格分隔、无时区），
    浏览器解析不可靠——Safari 直接得到 `Invalid Date`，Chrome 则按本地时区解释。
    统一输出 `2026-09-14T01:00:00Z`，前端 `new Date()` 在各浏览器行为一致
    （代码审查 P2-3）。

    前提：库内时间为 UTC。SQLite 的 `CURRENT_TIMESTAMP` 即 UTC；PG 侧 DDL 使用
    `TIMESTAMP`，若数据库服务器时区非 UTC，需另行调整列类型为 `TIMESTAMPTZ`。
    """
    if isinstance(value, datetime):
        dt = value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    else:
        raw = str(value or "").strip()
        if not raw:
            return ""
        try:
            dt = datetime.fromisoformat(raw.replace(" ", "T"))
        except ValueError:
            # 无法解析则原样返回，至少不丢信息
            return raw
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)

    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def epoch_from_db_time(value) -> float | None:
    """把数据库时间字段转为 UTC 秒，无法解析时返回 None。

    用于把「最近改密时间」与 JWT 的 `iat` 做先后比较（见 `middleware/auth.py`）。
    """
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, datetime):
        dt = value if value.tzinfo else value.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    try:
        dt = datetime.fromisoformat(str(value).replace(" ", "T"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.timestamp()

# 幂等迁移中可忽略的失败：SQLite 不支持 `ADD COLUMN IF NOT EXISTS`，
# 列已存在属预期路径
_IGNORABLE_MIGRATION_ERRORS = ("duplicate column name", "already exists")


def _is_ignorable_migration_error(exc: Exception) -> bool:
    message = str(exc).lower()
    return any(marker in message for marker in _IGNORABLE_MIGRATION_ERRORS)

_SQLITE_STATEMENTS = [
    """
    CREATE TABLE IF NOT EXISTS documents (
        id TEXT PRIMARY KEY,
        content TEXT NOT NULL,
        metadata TEXT DEFAULT '{}',
        doc_type TEXT DEFAULT 'text',
        embedding TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_documents_type ON documents (doc_type)",
    """
    CREATE TABLE IF NOT EXISTS chat_sessions (
        id TEXT PRIMARY KEY,
        user_id TEXT,
        title TEXT,
        messages TEXT DEFAULT '[]',
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_chat_sessions_user "
    "ON chat_sessions (user_id, updated_at)",
    # 增量迁移：SQLite 无 ADD COLUMN IF NOT EXISTS，重复执行会报「列已存在」
    # （由 ensure_tables 识别为可忽略）。user_id 曾漏在此清单里，导致升级旧库后
    # 会话功能静默不可用 —— 与 PG 侧保持对称（代码审查 P2-12）。
    "ALTER TABLE chat_sessions ADD COLUMN user_id TEXT",
    # 增量迁移：会话按角色分类（admin / user），用于分离普通用户与管理员的对话
    # 记录。SQLite / 老库会因重复列名失败，所以外层用 try/except 吞掉
    "ALTER TABLE chat_sessions ADD COLUMN session_type TEXT NOT NULL DEFAULT 'user'",
    "CREATE INDEX IF NOT EXISTS idx_chat_sessions_owner_type "
    "ON chat_sessions (user_id, session_type, updated_at)",
    """
    CREATE TABLE IF NOT EXISTS users (
        id TEXT PRIMARY KEY,
        username TEXT UNIQUE NOT NULL,
        password_hash TEXT NOT NULL,
        role TEXT NOT NULL DEFAULT 'user',
        nickname TEXT,
        avatar_key TEXT,
        password_changed_at TIMESTAMP,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    """,
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_users_username ON users (username)",
    # 增量迁移：改密时间用于让改密前的旧令牌立即失效（代码审查缺陷 2 附带）
    "ALTER TABLE users ADD COLUMN password_changed_at TIMESTAMP",
    """
    CREATE TABLE IF NOT EXISTS system_prompts (
        key TEXT PRIMARY KEY,
        content TEXT NOT NULL,
        version INTEGER NOT NULL DEFAULT 1,
        updated_by TEXT,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS user_behavior_logs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id TEXT,
        action TEXT NOT NULL,
        detail TEXT DEFAULT '{}',
        ip TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_behavior_user "
    "ON user_behavior_logs (user_id, created_at)",
    """
    CREATE TABLE IF NOT EXISTS prompt_history (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        key TEXT NOT NULL,
        version INTEGER NOT NULL,
        content TEXT NOT NULL,
        updated_by TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_prompt_history_key "
    "ON prompt_history (key, version)",
]

_POSTGRES_STATEMENTS = [
    """
    CREATE TABLE IF NOT EXISTS documents (
        id VARCHAR(64) PRIMARY KEY,
        content TEXT NOT NULL,
        metadata JSONB DEFAULT '{}',
        doc_type VARCHAR(16) DEFAULT 'text',
        embedding vector(512),
        created_at TIMESTAMP DEFAULT NOW()
    )
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_documents_embedding
        ON documents USING ivfflat (embedding vector_cosine_ops) WITH (lists = 100)
    """,
    """
    CREATE TABLE IF NOT EXISTS chat_sessions (
        id VARCHAR(64) PRIMARY KEY,
        title VARCHAR(255),
        messages JSONB DEFAULT '[]',
        created_at TIMESTAMP DEFAULT NOW(),
        updated_at TIMESTAMP DEFAULT NOW()
    )
    """,
    "ALTER TABLE chat_sessions ADD COLUMN IF NOT EXISTS user_id VARCHAR(64)",
    "ALTER TABLE chat_sessions ADD COLUMN IF NOT EXISTS session_type VARCHAR(16) NOT NULL DEFAULT 'user'",
    "CREATE INDEX IF NOT EXISTS idx_chat_sessions_user "
    "ON chat_sessions (user_id, updated_at DESC)",
    "CREATE INDEX IF NOT EXISTS idx_chat_sessions_owner_type "
    "ON chat_sessions (user_id, session_type, updated_at DESC)",
    """
    CREATE TABLE IF NOT EXISTS users (
        id VARCHAR(64) PRIMARY KEY,
        username VARCHAR(64) UNIQUE NOT NULL,
        password_hash VARCHAR(255) NOT NULL,
        role VARCHAR(16) NOT NULL DEFAULT 'user',
        nickname VARCHAR(64),
        avatar_key VARCHAR(255),
        password_changed_at TIMESTAMPTZ,
        created_at TIMESTAMP DEFAULT NOW()
    )
    """,
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_users_username ON users (username)",
    "ALTER TABLE users ADD COLUMN IF NOT EXISTS password_changed_at TIMESTAMPTZ",
    """
    CREATE TABLE IF NOT EXISTS system_prompts (
        key VARCHAR(64) PRIMARY KEY,
        content TEXT NOT NULL,
        version INTEGER NOT NULL DEFAULT 1,
        updated_by VARCHAR(64),
        updated_at TIMESTAMP DEFAULT NOW()
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS user_behavior_logs (
        id BIGSERIAL PRIMARY KEY,
        user_id VARCHAR(64),
        action VARCHAR(32) NOT NULL,
        detail JSONB DEFAULT '{}',
        ip VARCHAR(64),
        created_at TIMESTAMP DEFAULT NOW()
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_behavior_user "
    "ON user_behavior_logs (user_id, created_at DESC)",
    """
    CREATE TABLE IF NOT EXISTS prompt_history (
        id BIGSERIAL PRIMARY KEY,
        key VARCHAR(64) NOT NULL,
        version INTEGER NOT NULL,
        content TEXT NOT NULL,
        updated_by VARCHAR(64),
        created_at TIMESTAMP DEFAULT NOW()
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_prompt_history_key "
    "ON prompt_history (key, version)",
]


def json_field(column: str, key: str) -> str:
    """按方言返回 JSON 字段取值表达式（用于 WHERE 过滤）。"""
    if settings.db_backend == "sqlite":
        return f"json_extract({column}, '$.{key}')"
    return f"{column} ->> '{key}'"


def json_param(placeholder: str) -> str:
    """按方言返回 JSON 参数写入表达式（SQLite 直接写 TEXT，PG 需 CAST 为 jsonb）。"""
    if settings.db_backend == "sqlite":
        return placeholder
    return f"CAST({placeholder} AS jsonb)"


class DatabaseManager:
    """管理数据库连接（懒加载），支持 SQLite 与 PostgreSQL。"""

    def __init__(self) -> None:
        self._engine = None
        self._session_factory = None

    @property
    def dialect(self) -> str:
        return "postgres" if settings.db_backend == "postgres" else "sqlite"

    def _get_session_factory(self):
        if self._session_factory is None:
            if self.dialect == "sqlite":
                Path(settings.sqlite_path).parent.mkdir(parents=True, exist_ok=True)
                self._engine = create_engine(
                    settings.sqlalchemy_url,
                    connect_args={"check_same_thread": False},
                )
            else:
                self._engine = create_engine(settings.sqlalchemy_url, pool_pre_ping=True)
            self._session_factory = sessionmaker(bind=self._engine)
        return self._session_factory

    def get_session(self):
        return self._get_session_factory()()

    def init_vector_extension(self) -> None:
        """pgvector 扩展注册（仅 PostgreSQL 需要）。"""
        if self.dialect != "postgres":
            return
        with self.get_session() as session:
            session.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
            session.commit()

    def ensure_tables(self) -> None:
        """幂等建表 + 增量迁移。

        「列已存在」是幂等迁移的预期路径，降为 debug；其余失败说明迁移没生效
        （例如漏写 ADD COLUMN、DDL 语法错），必须显式暴露——原实现把它们统一
        吞成 warning，会让「升级旧库后某功能静默不可用」极难定位（P2-12）。
        """
        statements = (
            _POSTGRES_STATEMENTS if self.dialect == "postgres" else _SQLITE_STATEMENTS
        )
        failures: list[str] = []
        with self.get_session() as session:
            for statement in statements:
                try:
                    session.execute(text(statement))
                except Exception as exc:  # noqa: BLE001
                    label = " ".join(statement.split())[:100]
                    if _is_ignorable_migration_error(exc):
                        logger.debug("迁移语句已应用过，跳过：%s", label)
                        continue
                    logger.error("建表/迁移语句失败：%s", label, exc_info=True)
                    failures.append(label)
            session.commit()

        if failures:
            raise RuntimeError(
                "数据库初始化失败，以下语句未生效："
                + "；".join(failures)
                + "（本地开发可删除 ./data/rag.db 后重启）"
            )


class LocalStorage:
    """本地文件系统对象存储（零依赖默认）。"""

    def __init__(self) -> None:
        self._root = Path(settings.local_storage_dir)

    def _resolve(self, key: str) -> Path:
        """解析对象 key，拒绝越界路径（防路径遍历）。"""
        candidate = Path(key)
        if candidate.is_absolute() or ".." in candidate.parts:
            raise ValueError(f"非法对象 key: {key}")
        root = self._root.resolve()
        target = (root / candidate).resolve()
        if target != root and root not in target.parents:
            raise ValueError(f"非法对象 key: {key}")
        return target

    def upload_file(self, key: str, file_path: str) -> None:
        target = self._resolve(key)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(file_path, target)

    def get_bytes(self, key: str) -> bytes:
        """读取对象内容。对象不存在时抛 FileNotFoundError。"""
        target = self._resolve(key)
        if not target.is_file():
            raise FileNotFoundError(f"对象不存在: {key}")
        return target.read_bytes()

    def delete_file(self, key: str) -> bool:
        """删除对象，返回是否确实删除了内容（供头像替换时清理旧文件）。"""
        try:
            target = self._resolve(key)
        except ValueError:
            return False
        if target.is_file():
            target.unlink()
            return True
        return False


class MinioStorage:
    """MinIO 对象存储（生产可选）。"""

    def __init__(self) -> None:
        self._client = None
        self._bucket_ready = False

    def _get_client(self):
        if self._client is None:
            import boto3

            self._client = boto3.client(
                "s3",
                endpoint_url=f"http://{settings.minio_endpoint}",
                aws_access_key_id=settings.minio_access_key,
                aws_secret_access_key=settings.minio_secret_key,
            )
        return self._client

    def _ensure_bucket(self) -> None:
        if not self._bucket_ready:
            client = self._get_client()
            buckets = [b["Name"] for b in client.list_buckets().get("Buckets", [])]
            if settings.minio_bucket not in buckets:
                client.create_bucket(Bucket=settings.minio_bucket)
            self._bucket_ready = True

    def upload_file(self, key: str, file_path: str) -> None:
        self._ensure_bucket()
        self._get_client().upload_file(file_path, settings.minio_bucket, key)

    def get_bytes(self, key: str) -> bytes:
        """读取对象内容。对象不存在时抛 FileNotFoundError。"""
        self._ensure_bucket()
        from botocore.exceptions import ClientError

        try:
            body = self._get_client().get_object(
                Bucket=settings.minio_bucket, Key=key
            )["Body"]
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") in ("NoSuchKey", "404"):
                raise FileNotFoundError(f"对象不存在: {key}") from exc
            raise
        return body.read()

    def delete_file(self, key: str) -> bool:
        """删除对象，返回是否确实删除了内容。"""
        self._ensure_bucket()
        try:
            self._get_client().delete_object(Bucket=settings.minio_bucket, Key=key)
            return True
        except Exception:  # noqa: BLE001
            return False


db = DatabaseManager()
storage = LocalStorage() if settings.storage_backend == "local" else MinioStorage()
