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
from sqlalchemy import text  # noqa: E402

from app.main import app  # noqa: E402
from app.middleware.auth import create_access_token  # noqa: E402
from app.services.prompt_service import prompt_service  # noqa: E402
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
    # 特权端点会回查数据库校验主体与角色（verify_role_against_db 默认开启），
    # 因此必须用**真实存在**的 admin 账号签发令牌，不能用假 sub。
    from app.services.user_service import user_service

    admin_user = next(
        (u for u in user_service.list_users() if u["username"] == "e2e_admin"), None
    )
    if admin_user is None:
        admin_user = user_service.create_user(
            "e2e_admin", "Str0ng-Pass", role="admin"
        )
    admin_auth = {
        "Authorization": f"Bearer {create_access_token({'sub': admin_user['id'], 'role': 'admin'})}"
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

    resp = client.get("/api/knowledge/list", headers=admin_auth)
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

    # ---------- 10) 管理员接口 ----------
    ok &= check(
        client.get("/api/admin/users").status_code == 401, "无 token 访问管理员接口 → 401"
    )
    ok &= check(
        client.get("/api/admin/users", headers=auth).status_code == 403,
        "user 角色访问管理员接口 → 403",
    )

    resp = client.get("/api/admin/users", headers=admin_auth)
    ok &= check(resp.status_code == 200, "admin 读取用户列表")
    users = resp.json().get("users", [])
    ok &= check(
        any(u["username"] == username and "session_count" in u for u in users),
        "用户列表含 session_count（活跃度）",
    )

    resp = client.get(
        "/api/admin/behavior-logs", params={"limit": 20}, headers=admin_auth
    )
    ok &= check(
        resp.status_code == 200 and len(resp.json()["logs"]) > 0, "admin 读取行为日志"
    )

    # 提示词：覆盖 → 版本递增 → 历史 → 回滚 → 恢复默认
    prompt_key = "answer_generator"

    # 测试隔离：清理该 key 的覆盖与历史，避免多次运行累积导致断言失真
    cleanup = db.get_session()
    try:
        cleanup.execute(
            text("DELETE FROM prompt_history WHERE key = :k"), {"k": prompt_key}
        )
        cleanup.execute(
            text("DELETE FROM system_prompts WHERE key = :k"), {"k": prompt_key}
        )
        cleanup.commit()
    finally:
        cleanup.close()

    resp = client.get("/api/admin/prompts", headers=admin_auth)
    prompts = {p["key"]: p for p in resp.json()["prompts"]}
    ok &= check(
        prompt_key in prompts and not prompts[prompt_key]["is_overridden"],
        "提示词列表含默认项",
    )

    resp = client.put(
        f"/api/admin/prompts/{prompt_key}",
        json={"content": "E2E 覆盖提示词 v1"},
        headers=admin_auth,
    )
    ok &= check(
        resp.status_code == 200 and resp.json()["version"] == 1, "提示词覆盖成功(v=1)"
    )
    ok &= check(
        prompt_service.get(prompt_key) == "E2E 覆盖提示词 v1", "提示词热更新立即生效"
    )

    resp = client.put(
        f"/api/admin/prompts/{prompt_key}",
        json={"content": "E2E 覆盖提示词 v2"},
        headers=admin_auth,
    )
    ok &= check(resp.json()["version"] == 2, "再次覆盖 version=2")

    resp = client.get(f"/api/admin/prompts/{prompt_key}/history", headers=admin_auth)
    ok &= check(len(resp.json()["history"]) == 2, "提示词版本历史有 2 条")

    resp = client.post(
        f"/api/admin/prompts/{prompt_key}/rollback",
        json={"version": 1},
        headers=admin_auth,
    )
    ok &= check(
        resp.json()["version"] == 3
        and prompt_service.get(prompt_key) == "E2E 覆盖提示词 v1",
        "回滚到 v1 生效（并产生新版本 v3）",
    )

    resp = client.post(f"/api/admin/prompts/{prompt_key}/reset", headers=admin_auth)
    ok &= check(resp.json()["is_overridden"] is False, "提示词恢复默认")
    ok &= check(
        prompt_service.get(prompt_key) != "E2E 覆盖提示词 v1",
        "恢复默认后不再返回覆盖内容",
    )

    # 对话查看与摘要
    audit_sid = f"s_audit_{suffix}"
    client.post(
        "/api/sessions",
        json={
            "id": audit_sid,
            "title": "待审计会话",
            "messages": [
                {"role": "user", "content": "六类网线怎么选"},
                {"role": "assistant", "content": "建议按带宽与预算选择"},
            ],
        },
        headers=auth,
    )
    resp = client.get("/api/admin/conversations", headers=admin_auth)
    ok &= check(
        audit_sid in [c["id"] for c in resp.json()["conversations"]],
        "管理员可见任意用户会话",
    )

    resp = client.get(f"/api/admin/conversations/{audit_sid}", headers=admin_auth)
    ok &= check(
        resp.status_code == 200 and len(resp.json()["messages"]) == 2,
        "管理员读取会话详情",
    )
    ok &= check(resp.json()["username"] == username, "会话详情含归属用户名")

    resp = client.post(
        f"/api/admin/conversations/{audit_sid}/summary", headers=admin_auth
    )
    # 摘要依赖 LLM：区分「成功 / 未配置 Key / 上游不可达」三种明确结果，
    # 但不接受 500（未处理异常）—— 这本身就是错误处理是否到位的检验
    if resp.status_code == 200:
        ok &= check(bool(resp.json().get("summary")), "管理员生成会话摘要")
    elif resp.status_code == 503:
        ok &= check(True, "摘要接口：未配置 LLM API Key → 503（明确拒绝）")
    elif resp.status_code == 502:
        ok &= check(True, "摘要接口：LLM 上游不可达 → 502（明确降级，非未处理异常）")
    else:
        ok &= check(
            False, f"摘要接口返回未预期状态 {resp.status_code}: {resp.text[:120]}"
        )

    client.delete(f"/api/sessions/{audit_sid}", headers=auth)

    print("\n结果:", "全部通过" if ok else "存在失败项")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
