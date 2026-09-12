"""端到端验证（需 PostgreSQL + MinIO 就绪）。

覆盖 M5 的真实数据库路径：
建表 → 注册 → 重复注册 → 弱密码 → 登录 → 错误密码 → 权限(403) →
个人资料读写 → 会话 CRUD → 越权(IDOR) → 行为日志落库

用法（在 backend 目录下）：
    python scripts/check_env.py     # 先确认环境就绪
    python scripts/e2e_smoke.py
"""
import asyncio
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402
from app.middleware.auth import create_access_token  # noqa: E402
from app.services.storage import db  # noqa: E402


def check(condition: bool, message: str) -> bool:
    print(f"{'PASS' if condition else 'FAIL'}  {message}")
    return condition


def register(client: TestClient, username: str, password: str) -> tuple[int, str]:
    resp = client.post(
        "/api/auth/register", json={"username": username, "password": password}
    )
    token = resp.json().get("token", "") if resp.status_code == 200 else ""
    return resp.status_code, token


def main() -> int:
    ok = True
    suffix = uuid.uuid4().hex[:8]
    password = "E2e-Str0ng-Pass"

    # ---------- 0) 建表（幂等） ----------
    try:
        db.init_vector_extension()
        db.ensure_tables()
        ok &= check(True, "数据库建表完成")
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL  数据库不可用 -> {type(exc).__name__}: {exc}")
        print("      请先启动 PostgreSQL（docker-compose up -d）后重试")
        return 1

    client = TestClient(app, raise_server_exceptions=False)

    # ---------- 1) 注册 ----------
    username = f"e2e_{suffix}"
    status, token = register(client, username, password)
    ok &= check(status == 200 and bool(token), f"注册成功并返回 token ({status})")
    auth = {"Authorization": f"Bearer {token}"}

    status, _ = register(client, username, password)
    ok &= check(status == 400, "重复用户名 → 400")

    status, _ = register(client, f"weak_{suffix}", "123")
    ok &= check(status in (400, 422), "弱密码被拒")

    # ---------- 2) 登录 ----------
    resp = client.post(
        "/api/auth/login", json={"username": username, "password": password}
    )
    ok &= check(
        resp.status_code == 200 and bool(resp.json().get("token")), "登录成功"
    )

    resp = client.post(
        "/api/auth/login", json={"username": username, "password": "wrong-pass"}
    )
    ok &= check(resp.status_code == 401, "错误密码 → 401")

    # ---------- 3) 权限 ----------
    ok &= check(
        client.post(
            "/api/knowledge/upload", files={"file": ("a.txt", b"x")}, headers=auth
        ).status_code
        == 403,
        "user 访问管理员接口 → 403",
    )

    # ---------- 4) 个人资料 ----------
    resp = client.get("/api/user/profile", headers=auth)
    ok &= check(
        resp.status_code == 200 and resp.json().get("username") == username,
        "读取个人资料",
    )
    resp = client.put("/api/user/profile", json={"nickname": "E2E 昵称"}, headers=auth)
    ok &= check(
        resp.status_code == 200 and resp.json().get("nickname") == "E2E 昵称",
        "更新昵称生效",
    )

    # ---------- 5) 会话 CRUD ----------
    session_id = f"s_{suffix}"
    resp = client.post(
        "/api/sessions",
        json={
            "id": session_id,
            "title": "E2E 会话",
            "messages": [{"role": "user", "content": "你好"}],
        },
        headers=auth,
    )
    ok &= check(resp.status_code == 200, "会话保存")

    # 幂等：重复保存同一 id 不报错
    resp = client.post(
        "/api/sessions",
        json={"id": session_id, "title": "E2E 会话(改)", "messages": []},
        headers=auth,
    )
    ok &= check(resp.status_code == 200, "重复保存同一会话 id 幂等")

    resp = client.get("/api/sessions", headers=auth)
    ok &= check(
        resp.status_code == 200
        and any(s["id"] == session_id for s in resp.json()["sessions"]),
        "会话出现在列表",
    )

    resp = client.get(f"/api/sessions/{session_id}", headers=auth)
    ok &= check(resp.status_code == 200 and resp.json().get("title") == "E2E 会话(改)", "读取会话详情")

    # ---------- 6) 越权隔离（IDOR） ----------
    other_name = f"e2e_other_{suffix}"
    other_status, other_token = register(client, other_name, password)
    if other_status == 200:
        resp = client.get(
            f"/api/sessions/{session_id}",
            headers={"Authorization": f"Bearer {other_token}"},
        )
        ok &= check(resp.status_code == 404, "他人会话不可读 → 404 (IDOR 防护)")
        resp = client.delete(
            f"/api/sessions/{session_id}",
            headers={"Authorization": f"Bearer {other_token}"},
        )
        ok &= check(resp.status_code == 404, "他人会话不可删 → 404")
    else:
        ok &= check(False, "第二个测试用户注册失败")

    # ---------- 7) 删除 ----------
    ok &= check(
        client.delete(f"/api/sessions/{session_id}", headers=auth).status_code == 200,
        "会话删除",
    )
    ok &= check(
        client.get(f"/api/sessions/{session_id}", headers=auth).status_code == 404,
        "删除后详情 → 404",
    )

    # ---------- 8) 行为日志落库 ----------
    from app.services.behavior_service import behavior_service

    logs = behavior_service.recent(limit=50)
    actions = {entry["action"] for entry in logs}
    ok &= check("register" in actions, "行为日志记录了 register")
    ok &= check("login_failed" in actions, "行为日志记录了 login_failed")
    ok &= check("delete_session" in actions, "行为日志记录了 delete_session")

    # ---------- 9) RAG 核心链路：上传 → 向量化 → 检索 → 删除 ----------
    admin_auth = {
        "Authorization": f"Bearer {create_access_token({'sub': 'e2e_admin', 'role': 'admin'})}"
    }
    doc_text = (
        "六类网线支持 250MHz 带宽，适用于千兆以太网。"
        "综合布线系统设计应符合 GB50311 规范要求。"
    )
    resp = client.post(
        "/api/knowledge/upload",
        files={"file": ("e2e_weak_current.txt", doc_text.encode("utf-8"), "text/plain")},
        data={"strategy": "paragraph"},
        headers=admin_auth,
    )
    ok &= check(
        resp.status_code == 200 and resp.json().get("chunks", 0) > 0,
        "文档上传并切片入库",
    )

    resp = client.get("/api/knowledge/list")
    filenames = [d["filename"] for d in resp.json().get("documents", [])]
    ok &= check("e2e_weak_current.txt" in filenames, "文档出现在知识库列表")

    from app.tools.keyword_search import KeywordSearchTool  # noqa: E402
    from app.tools.vector_search import VectorSearchTool  # noqa: E402

    vector_result = asyncio.run(
        VectorSearchTool().execute("六类网线的带宽是多少", top_k=3)
    )
    ok &= check(
        vector_result.success and len(vector_result.data) > 0, "向量检索命中"
    )
    if vector_result.data:
        ok &= check("六类网线" in vector_result.data[0].content, "向量检索 top1 内容相关")

    keyword_result = asyncio.run(KeywordSearchTool().execute("GB50311", top_k=3))
    ok &= check(
        keyword_result.success and len(keyword_result.data) > 0, "关键词检索命中规范编号"
    )

    resp = client.delete(
        "/api/knowledge/delete",
        params={"filename": "e2e_weak_current.txt"},
        headers=admin_auth,
    )
    ok &= check(resp.status_code == 200, "文档删除")

    print("\n结果:", "全部通过" if ok else "存在失败项")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
