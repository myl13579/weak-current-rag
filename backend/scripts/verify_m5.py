"""M5 认证 / 授权 / 会话接口验证。

真实执行（无需数据库）：密码哈希、路由注册、401/403 鉴权链、WS 复用 token。
依赖数据库的 CRUD（注册/登录/资料/会话读写）需 PostgreSQL，属端到端验证范围。

用法（在 backend 目录下）：
    python scripts/verify_m5.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402
from app.middleware.auth import create_access_token, hash_password, verify_password  # noqa: E402


def check(condition: bool, message: str) -> bool:
    print(f"{'PASS' if condition else 'FAIL'}  {message}")
    return condition


def main() -> int:
    ok = True

    # ---------- 密码哈希 ----------
    hashed = hash_password("Str0ng-Pass")
    ok &= check(hashed.startswith("$2b$") and len(hashed) >= 59, "bcrypt 哈希格式正确($2b$)")
    ok &= check(verify_password("Str0ng-Pass", hashed), "正确密码校验通过")
    ok &= check(not verify_password("wrong-pass", hashed), "错误密码校验失败")
    ok &= check(not verify_password("x", "not-a-hash"), "非法哈希返回 False 且不抛异常")
    try:
        hash_password("a" * 100)
        ok &= check(False, "超长密码(>72字节)应被拒绝")
    except ValueError:
        ok &= check(True, "超长密码(>72字节)被拒绝")

    # ---------- 路由注册 ----------
    # 注意：FastAPI 0.141 使用 _IncludedRouter 延迟展开，app.routes 不含子路由；
    # 因此通过 OpenAPI schema 获取完整路径集合。
    paths = set(app.openapi()["paths"].keys())
    for path in (
        "/api/auth/register",
        "/api/auth/login",
        "/api/user/profile",
        "/api/user/avatar",
        "/api/sessions",
    ):
        ok &= check(path in paths, f"路由已注册: {path}")

    # ---------- 鉴权链（不触达数据库） ----------
    client = TestClient(app, raise_server_exceptions=False)

    ok &= check(
        client.get("/api/sessions").status_code == 401,
        "无 token 访问 /api/sessions → 401",
    )
    ok &= check(
        client.post("/api/knowledge/upload", files={"file": ("a.txt", b"x")}).status_code
        == 401,
        "无 token 上传文档 → 401",
    )

    user_token = create_access_token({"sub": "u1", "role": "user"})
    auth = {"Authorization": f"Bearer {user_token}"}
    ok &= check(
        client.post(
            "/api/knowledge/upload", files={"file": ("a.txt", b"x")}, headers=auth
        ).status_code
        == 403,
        "user 角色上传文档 → 403",
    )
    ok &= check(
        client.get("/api/user/profile", headers=auth).status_code not in (401, 403),
        "user token 通过鉴权层（进入业务逻辑）",
    )

    # ---------- WS 复用 M5 签发的 token ----------
    with client.websocket_connect("/ws/chat") as ws:
        ws.send_json({"type": "auth", "token": user_token})
        ok &= check(
            ws.receive_json().get("type") == "auth_ok", "WS 认证复用 M5 签发的 token"
        )

    print("\n结果:", "全部通过" if ok else "存在失败项")
    print("注: 依赖数据库的 CRUD 需 PostgreSQL，属端到端验证范围")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
