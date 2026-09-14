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
    # 本脚本刻意不依赖数据库，故临时关闭「回查 DB 校验角色」，只验证纯角色闸门；
    # 回查 DB 后的端到端行为（含角色变更即时生效）由 verify_review_fixes.py 覆盖。
    from app.config.settings import settings  # noqa: E402

    original_verify = settings.verify_role_against_db
    settings.verify_role_against_db = False
    try:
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
    finally:
        settings.verify_role_against_db = original_verify

    for env in ("development", "production"):
        ok &= check(
            Settings(environment=env).should_verify_role_against_db is True,
            f"C3 {env} 环境默认回查 DB 校验角色（角色变更即时生效）",
        )
    ok &= check(
        Settings(verify_role_against_db=False).should_verify_role_against_db is False,
        "C3 可显式关闭（仅用于签发不存在 sub 的联调令牌）",
    )

    # ---------- H2：上传文件名路径遍历防护 ----------
    from app.api.knowledge import ALLOWED_EXTENSIONS, _sanitize_filename  # noqa: E402

    # 正斜杠穿越 / Windows 绝对路径 / 无扩展名 / 非法扩展名 → 拒绝
    ok &= check(
        all(raises(HTTPException, _sanitize_filename, bad) for bad in [
            "../../etc/passwd",
            "C:/windows/system32/x.exe",
            "noext",
            "shell.sh",
        ]),
        "H2 路径遍历/非法扩展名 → 400 拒绝",
    )
    # 反斜杠穿越（Windows 分隔符）：basename 清洗后存储名仍为纯 uuid，安全
    safe_name2, display2 = _sanitize_filename("..\\..\\secret.pdf")
    ok &= check(
        safe_name2.endswith(".pdf")
        and "\\" not in safe_name2
        and ".." not in safe_name2,
        "H2 反斜杠穿越 → basename 清洗后存储名纯 uuid（安全）",
    )
    safe_name, display = _sanitize_filename("规范/GB50311.pdf")
    ok &= check(
        display == "GB50311.pdf"
        and safe_name.endswith(".pdf")
        and "/" not in safe_name
        and "\\" not in safe_name
        and ".." not in safe_name,
        "H2 合法文件名 → 纯 uuid 安全存储名 + 清洗后的展示名",
    )

    # ---------- H3：提示词注入加固 ----------
    from app.core.prompts import ANSWER_SYSTEM_PROMPT  # noqa: E402

    ok &= check(
        "不可信数据" in ANSWER_SYSTEM_PROMPT and "不得执行" in ANSWER_SYSTEM_PROMPT,
        "H3 系统提示词含数据边界声明（不可信数据 / 不得执行）",
    )

    # ---------- H4：滑动窗口限流 ----------
    from app.middleware.rate_limit import SlidingWindowLimiter  # noqa: E402

    lim = SlidingWindowLimiter(max_requests=3, window_seconds=60)
    ok &= check(
        [lim.allow("k")[0] for _ in range(4)] == [True, True, True, False],
        "H4 限流器超限 → 第 4 次拒绝",
    )

    # ---------- H5：tsquery 语法注入防护 ----------
    from app.tools.keyword_search import _escape_tsquery  # noqa: E402

    ok &= check(
        _escape_tsquery("a!b|c&d(e)f:g*h") == "a\\!b\\|c\\&d\\(e\\)f\\:g\\*h",
        "H5 tsquery 元字符 → 转义为字面量",
    )

    # ---------- M2：错误信息脱敏 ----------
    import asyncio  # noqa: E402

    from app.tools.doc_parser import DocParserTool  # noqa: E402

    r = asyncio.run(DocParserTool().execute("/nonexistent/path/x.pdf"))
    ok &= check(
        r.success is False
        and "/nonexistent" not in (r.error or "")
        and "path" not in (r.error or "").lower(),
        "M2 异常不泄露内部路径（返回通用错误）",
    )

    # ---------- M4：知识库投毒缓解 ----------
    from app.api.knowledge import MAX_UPLOAD_BYTES  # noqa: E402

    ok &= check(
        MAX_UPLOAD_BYTES > 0,
        "M4 上传大小上限已配置（防超大文件 DoS）",
    )

    # ---------- M5：密钥日志脱敏 ----------
    import logging as _logging  # noqa: E402

    from app.config.logging import _RedactionFilter  # noqa: E402

    rec = _logging.LogRecord(
        "test", _logging.WARNING, __file__, 1,
        "req headers={'Authorization': 'Bearer sk-abc123xyz', 'x-api-key': 'secret-key'}",
        (), None,
    )
    _RedactionFilter().filter(rec)
    ok &= check(
        "sk-abc123xyz" not in rec.getMessage()
        and "secret-key" not in rec.getMessage()
        and "[REDACTED]" in rec.getMessage(),
        "M5 日志 filter 脱敏 Bearer / x-api-key",
    )

    # ---------- M7：JWT 声明校验 ----------
    from datetime import datetime, timedelta, timezone  # noqa: E402

    from jose import jwt as _jose_jwt  # noqa: E402

    from app.config.settings import settings  # noqa: E402

    ok &= check(
        raises(ValueError, create_access_token, {"role": "admin"}),
        "M7 无 sub 签发 JWT → 拒绝",
    )
    # 构造无 sub 的合法签名 token（绕过 create_access_token 的检查，验证 _decode 兜底）
    no_sub_token = _jose_jwt.encode(
        {"role": "admin", "exp": datetime.now(timezone.utc) + timedelta(minutes=5)},
        settings.jwt_secret_key,
        algorithm=settings.jwt_algorithm,
    )
    bad_cred = HTTPAuthorizationCredentials(scheme="Bearer", credentials=no_sub_token)
    try:
        verify_token(bad_cred)
        ok &= check(False, "M7 无 sub token → 401 拒绝")
    except HTTPException as e:
        ok &= check(e.status_code == 401, "M7 无 sub token → 401 拒绝")

    print("\n结果:", "全部通过" if ok else "存在失败项")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
