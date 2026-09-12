"""环境自检：依赖完整性 + 外部服务连通性。

端到端验证前的第一道关卡。区分两类失败：
- 依赖缺失 → 可直接 pip 修复
- 服务不可达 → 需要启动 PostgreSQL / MinIO

用法（在 backend 目录下）：
    python scripts/check_env.py
"""
import importlib
import socket
import sys
from pathlib import Path
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

REQUIRED_MODULES: list[tuple[str, str]] = [
    ("fastapi", "Web 框架"),
    ("sqlalchemy", "数据库引擎"),
    ("psycopg2", "PostgreSQL 驱动 (psycopg2-binary)"),
    ("pgvector", "pgvector 类型支持"),
    ("fastembed", "本地 Embedding (bge-small-zh-v1.5)"),
    ("fitz", "PDF 解析 (PyMuPDF)"),
    ("docx", "Word 解析 (python-docx)"),
    ("boto3", "MinIO 客户端"),
    ("jose", "JWT (python-jose)"),
    ("bcrypt", "密码哈希"),
    ("langchain_core", "LangChain 核心"),
    ("langgraph", "LangGraph 编排"),
    ("langchain_openai", "ChatOpenAI 接入"),
    ("langchain_classic", "EnsembleRetriever / CompressionRetriever"),
]


def check_modules() -> bool:
    ok = True
    for module, desc in REQUIRED_MODULES:
        try:
            mod = importlib.import_module(module)
            version = getattr(mod, "__version__", "")
            print(f"PASS  依赖 {module:<20} {version:<12} {desc}")
        except Exception as exc:  # noqa: BLE001
            ok = False
            print(f"FAIL  依赖 {module:<20} {'-':<12} {desc} -> {type(exc).__name__}")
    return ok


def check_dialect() -> bool:
    """验证 SQLAlchemy 能解析当前配置的连接串（即驱动确实可用）。"""
    from sqlalchemy import create_engine

    from app.config.settings import settings

    try:
        create_engine(settings.sqlalchemy_url)
        print(f"PASS  SQLAlchemy 可解析 {settings.db_backend} 方言")
        return True
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL  SQLAlchemy 方言解析失败 -> {type(exc).__name__}: {exc}")
        return False


def check_local_db() -> bool:
    """零依赖模式：SQLite 可直接建库建表。"""
    from app.config.settings import settings
    from app.services.storage import db

    try:
        db.ensure_tables()
        print(f"PASS  SQLite 可用并已建表 ({settings.sqlite_path})")
        return True
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL  SQLite 初始化失败 -> {type(exc).__name__}: {exc}")
        return False


def check_local_storage() -> bool:
    """零依赖模式：本地对象存储目录可写。"""
    from app.config.settings import settings

    try:
        path = Path(settings.local_storage_dir)
        path.mkdir(parents=True, exist_ok=True)
        print(f"PASS  本地对象存储可写 ({path})")
        return True
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL  本地对象存储不可写 -> {type(exc).__name__}: {exc}")
        return False


def check_embedding() -> bool:
    """验证本地 Embedding 可用（首次会下载 ~90MB 模型，之后走缓存）。"""
    import asyncio

    try:
        from app.services.embedding import embedding_service

        vector = asyncio.run(embedding_service.embed_text("弱电测试"))
        if vector and len(vector) == embedding_service.EMBEDDING_DIM:
            print(f"PASS  本地 Embedding 可用 (dim={len(vector)})")
            return True
        print(f"FAIL  Embedding 维度异常: {len(vector) if vector else 0}")
        return False
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL  本地 Embedding 不可用 -> {type(exc).__name__}: {exc}")
        return False


def check_tcp(host: str, port: int, label: str) -> bool:
    with socket.socket() as sock:
        sock.settimeout(2)
        try:
            sock.connect((host, port))
            print(f"PASS  {label} 可达 ({host}:{port})")
            return True
        except Exception:  # noqa: BLE001
            print(f"FAIL  {label} 不可达 ({host}:{port}) —— 需启动服务")
            return False


def main() -> int:
    from app.config.settings import settings

    ok = check_modules()
    ok &= check_dialect()
    ok &= check_embedding()

    if settings.db_backend == "sqlite":
        ok &= check_local_db()
    else:
        parsed = urlparse(settings.database_url)
        ok &= check_tcp(
            parsed.hostname or "localhost", parsed.port or 5432, "PostgreSQL"
        )

    if settings.storage_backend == "local":
        ok &= check_local_storage()
    else:
        host, _, port = settings.minio_endpoint.partition(":")
        ok &= check_tcp(host or "localhost", int(port or 9000), "MinIO")

    print("\n结果:", "环境就绪" if ok else "环境未就绪（见上方 FAIL 项）")
    print(
        f"当前模式: DB={settings.db_backend} / Storage={settings.storage_backend} "
        f"（零依赖模式无需启动任何外部服务）"
    )
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
