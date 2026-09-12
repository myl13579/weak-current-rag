"""安全 Critical 修复验证（C1–C4）。

不依赖数据库与 API Key：
- C1/C4：生产环境弱密钥/弱凭证必须拒绝启动；开发环境不阻塞
- C2：verify_token 无凭证 / 非法 token 必须 401，合法 token 正常解析
- C3：require_role 角色错配必须 403

用法（在 backend 目录下）：
    python scripts/verify_security.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi import HTTPException  # noqa: E402
from fastapi.security import HTTPAuthorizationCredentials  # noqa: E402
from pydantic import ValidationError  # noqa: E402

from app.config.settings import DEFAULT_JWT_SECRET, Settings  # noqa: E402
from app.middleware.auth import (  # noqa: E402
    create_access_token,
    require_role,
    verify_token,
)


def check(condition: bool, message: str) -> bool:
    print(f"{'PASS' if condition else 'FAIL'}  {message}")
    return condition


def raises(exc_type, fn, *args, **kwargs) -> bool:
    try:
        fn(*args, **kwargs)
    except exc_type:
        return True
    except Exception as e:  # noqa: BLE001
        print(f"      未预期异常: {type(e).__name__}: {e}")
        return False
    return False


_WEAK = dict(
    jwt_secret_key=DEFAULT_JWT_SECRET,
    database_url="postgresql://user:password@localhost:5432/dbname",
    minio_secret_key="minioadmin123",
)
_STRONG = dict(
    jwt_secret_key="a" * 48,
    database_url="postgresql://rag_user:Str0ng_Pass@db:5432/rag",
    minio_secret_key="S3cret-Minio-Key-2026",
)


def main() -> int:
    ok = True

    # ---------- C1 / C4：配置强校验 ----------
    ok &= check(
        raises(ValidationError, lambda: Settings(environment="production", **_WEAK)),
        "C1/C4 生产环境 + 弱密钥/弱凭证 → 拒绝启动",
    )
    ok &= check(
        not raises(ValidationError, lambda: Settings(environment="production", **_STRONG)),
        "C1/C4 生产环境 + 强配置 → 正常加载",
    )
    ok &= check(
        not raises(ValidationError, lambda: Settings(environment="development", **_WEAK)),
        "C1/C4 开发环境 + 弱配置 → 仅告警不阻塞",
    )

    # ---------- C2：强制认证 ----------
    ok &= check(raises(HTTPException, verify_token, None), "C2 无凭证访问 → 抛异常")
    try:
        verify_token(None)
    except HTTPException as e:
        ok &= check(e.status_code == 401, "C2 无凭证 → 401")

    bad = HTTPAuthorizationCredentials(scheme="Bearer", credentials="not-a-jwt")
    try:
        verify_token(bad)
    except HTTPException as e:
        ok &= check(e.status_code == 401, "C2 非法 token → 401")

    good = HTTPAuthorizationCredentials(
        scheme="Bearer", credentials=create_access_token({"sub": "t", "role": "admin"})
    )
    payload = verify_token(good)
    ok &= check(
        payload.get("sub") == "t" and payload.get("role") == "admin",
        "C2 合法 token → 正确解析",
    )

    # ---------- C3：集中式角色授权 ----------
    admin_only = require_role("admin")
    ok &= check(
        admin_only(payload={"role": "admin", "sub": "a"}).get("role") == "admin",
        "C3 admin 角色 → 放行",
    )
    try:
        admin_only(payload={"role": "user", "sub": "u"})
        ok &= check(False, "C3 user 角色访问 admin 接口 → 403")
    except HTTPException as e:
        ok &= check(e.status_code == 403, "C3 user 角色访问 admin 接口 → 403")

    print("\n结果:", "全部通过" if ok else "存在失败项")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
