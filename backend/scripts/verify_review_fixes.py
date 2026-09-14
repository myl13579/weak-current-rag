"""代码审查整改回归测试（按批次的验收用例）。

覆盖 `docs/code-review-2026-09-14.md` 中已修复项的验收断言 + 相邻功能回归，
每个批次追加用例，一次运行即可确认「修复生效且未破坏既有行为」。

隔离策略：在导入 `app.*` 之前改写环境变量，指向临时目录下的 SQLite 与对象存储，
不触碰 `backend/data/` 与 `backend/uploads/` 的真实数据。

用法（在 backend 目录下）：
    python scripts/verify_review_fixes.py
"""
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

# ---- 必须在导入 app.* 之前设置：settings 在导入期实例化 ----
_TMP = Path(tempfile.mkdtemp(prefix="wcr_verify_"))
os.environ["DB_BACKEND"] = "sqlite"
os.environ["SQLITE_PATH"] = str(_TMP / "verify.db")
os.environ["CHECKPOINT_DB_PATH"] = str(_TMP / "checkpoints.db")
os.environ["LOCAL_STORAGE_DIR"] = str(_TMP / "blobs")
os.environ["RATE_LIMIT_ENABLED"] = "false"  # 限流由 verify_security.py H4 专项覆盖
os.environ["ENVIRONMENT"] = "development"
# 置空 LLM Key → is_llm_configured() 为 False，图走「澄清/降级」出口，
# 端到端用例无需联网、结果确定，同时不影响鉴权与 WS 链路的验证。
os.environ["DEEPSEEK_API_KEY"] = ""
os.environ["CLAUDE_API_KEY"] = ""
os.environ["COHERE_API_KEY"] = ""

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402
from app.services.user_service import user_service  # noqa: E402

_PASS = 0
_FAIL: list[str] = []


def check(condition: bool, message: str) -> bool:
    global _PASS
    if condition:
        _PASS += 1
        print(f"PASS  {message}")
    else:
        _FAIL.append(message)
        print(f"FAIL  {message}")
    return condition


def _register(client: TestClient, username: str) -> dict:
    resp = client.post(
        "/api/auth/register",
        json={"username": username, "password": "Str0ng-Pass", "nickname": username},
    )
    assert resp.status_code == 200, f"注册失败 {username}: {resp.status_code} {resp.text}"
    return resp.json()


def _headers(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


# ======================================================================
# P0-3 会话保存失败必须显式报错（原实现静默 200，前端误报成功）
# ======================================================================


def test_p0_3_session_save_contract(client: TestClient) -> None:
    print("\n--- P0-3 会话保存/删除错误不再被吞掉 ---")

    alice = _register(client, "alice_p03")
    bob = _register(client, "bob_p03")
    sid = "sess_p03_shared"

    # 1) 本人首次保存 → 200 saved
    r = client.post(
        "/api/sessions",
        json={"id": sid, "title": "A 的会话", "messages": [{"role": "user", "content": "hi"}]},
        headers=_headers(alice["token"]),
    )
    check(
        r.status_code == 200 and r.json().get("status") == "saved",
        f"本人首次保存会话 → 200 saved（实际 {r.status_code}）",
    )

    # 2) 同一 id 被他人占用 → 必须 409，而不是静默 200（P0-3 核心）
    r = client.post(
        "/api/sessions",
        json={"id": sid, "title": "B 抢占", "messages": []},
        headers=_headers(bob["token"]),
    )
    check(
        r.status_code == 409,
        f"他人占用同一 session_id → 409（实际 {r.status_code}，修复前为 200 saved）",
    )

    # 3) 他人会话内容未被覆盖
    r = client.get(f"/api/sessions/{sid}", headers=_headers(alice["token"]))
    ok = r.status_code == 200 and r.json()["title"] == "A 的会话"
    check(ok, "冲突写入未覆盖原会话内容（所有权隔离生效）")

    # 4) 本人重复保存自己的会话 → 幂等 UPSERT 仍为 200
    r = client.post(
        "/api/sessions",
        json={"id": sid, "title": "A 改名", "messages": []},
        headers=_headers(alice["token"]),
    )
    check(
        r.status_code == 200 and r.json().get("status") == "saved",
        f"本人重复保存自己的会话 → 200（UPSERT 幂等未被破坏，实际 {r.status_code}）",
    )

    # 5) 删除：本人 200 / 他人 404
    r = client.delete(f"/api/sessions/{sid}", headers=_headers(bob["token"]))
    check(r.status_code == 404, f"他人删除会话 → 404（实际 {r.status_code}）")
    r = client.delete(f"/api/sessions/{sid}", headers=_headers(alice["token"]))
    check(
        r.status_code == 200 and r.json().get("status") == "deleted",
        f"本人删除会话 → 200 deleted（实际 {r.status_code}）",
    )

    # 6) 超过 max_session_messages（400）仍被拒
    r = client.post(
        "/api/sessions",
        json={"id": "sess_p03_flood", "title": "t", "messages": [{}] * 401},
        headers=_headers(alice["token"]),
    )
    check(r.status_code == 422, f"消息数超上限 → 422（实际 {r.status_code}）")

    # 7) 列表只返回本人会话
    client.post(
        "/api/sessions",
        json={"id": "sess_p03_list", "title": "自己的", "messages": []},
        headers=_headers(alice["token"]),
    )
    ids = {s["id"] for s in client.get("/api/sessions", headers=_headers(alice["token"])).json()["sessions"]}
    check("sess_p03_list" in ids, "会话列表包含本人会话")
    check(
        all(i.startswith("sess_p03_") for i in ids),
        "会话列表不含他人会话（所有权过滤生效）",
    )


# ======================================================================
# P0-2 多轮记忆：session_id 必须落到同一 thread_id
# ======================================================================


def test_p0_2_session_thread_mapping(client: TestClient) -> None:
    print("\n--- P0-2 多轮记忆 thread_id 映射 ---")

    from app.core.graph import _config

    # thread_id 必须由 user_id + session_id 共同构成，避免跨用户读写记忆
    cfg = _config("sess-abc", "user-1")
    check(
        cfg["configurable"]["thread_id"] == "user-1:sess-abc",
        "同一 (user_id, session_id) → 稳定 thread_id",
    )
    check(_config("sess-abc", "user-1") == cfg, "重复调用得到同一 thread_id（记忆可累积）")
    check(
        _config("sess-abc", "user-2")["configurable"]["thread_id"] != cfg["configurable"]["thread_id"],
        "不同用户同一 session_id → 不同 thread_id（防越权读写记忆）",
    )
    check(
        _config(None, "user-1")["configurable"]["thread_id"].startswith("ephemeral-"),
        "session_id 缺失时退化为一次性 thread（前端漏传时不会串记忆）",
    )


# ======================================================================
# P0-1 nginx 必须转发 WebSocket（静态配置校验，无需容器）
# ======================================================================


def test_p0_1_nginx_ws_proxy() -> None:
    print("\n--- P0-1 nginx 反代需包含 /ws/ 升级转发 ---")

    conf = Path(__file__).resolve().parents[2] / "frontend" / "nginx.conf"
    text = conf.read_text(encoding="utf-8")
    for needle, desc in (
        ("location /ws/", "存在 location /ws/ 段"),
        ("proxy_http_version 1.1", "声明 HTTP/1.1（WebSocket 升级前提）"),
        ("$http_upgrade", "透传 Upgrade 头"),
        ('Connection "upgrade"', "设置 Connection: upgrade"),
    ):
        check(needle in text, f"nginx.conf {desc}")


# ======================================================================
# 端到端：WS 首帧认证 → 单轮问答 → done 帧契约 → 会话持久化
# ======================================================================


def test_e2e_ws_chat_roundtrip(client: TestClient) -> None:
    print("\n--- 端到端：WS 问答链路（LLM 置空 → 走确定性降级出口）---")

    user = _register(client, "erin_e2e")
    token = user["token"]
    session_id = "sess_e2e_1"

    with client.websocket_connect("/ws/chat") as ws:
        ws.send_json({"type": "auth", "token": token})
        first = ws.receive_json()
        check(first.get("type") == "auth_ok", "首帧 auth → auth_ok")
        check(first.get("role") == "user", f"auth_ok 回传角色（实际 {first.get('role')}）")

        # 携带 session_id：应与后端 thread_id 映射规则一致
        ws.send_json(
            {"type": "message", "query": "综合布线包含哪些子系统？", "role": "user", "session_id": session_id}
        )
        frames, done = [], None
        for _ in range(200):
            frame = ws.receive_json()
            frames.append(frame.get("type"))
            if frame.get("type") in ("done", "error"):
                done = frame
                break

        check(done is not None, "一轮问答在有限帧内结束（未挂起）")
        check(done is not None and done.get("type") == "done", f"结束帧为 done（实际 {frames}）")
        if done and done.get("type") == "done":
            for field in ("answer", "references", "from_web", "needs_clarification"):
                check(field in done, f"done 帧包含契约字段 {field}")
            check(bool(done.get("answer")), "done 帧携带非空 answer")
            check(isinstance(done.get("references"), list), "references 为数组")

        # 非法帧不应崩溃连接
        ws.send_json({"type": "ping", "ts": 123})
        check(ws.receive_json().get("type") == "pong", "ping → pong（连接仍可用）")

    # 会话持久化：与前端 saveSession 同构
    r = client.post(
        "/api/sessions",
        json={
            "id": session_id,
            "title": "端到端",
            "messages": [{"role": "user", "content": "q"}, {"role": "assistant", "content": "a"}],
        },
        headers=_headers(token),
    )
    check(r.status_code == 200, f"问答后保存会话 → 200（实际 {r.status_code}）")
    r = client.get(f"/api/sessions/{session_id}", headers=_headers(token))
    check(
        r.status_code == 200 and len(r.json()["messages"]) == 2,
        "会话详情回读 2 条消息",
    )


# ======================================================================
# 相邻功能回归：认证 / 资料 / 权限
# ======================================================================


def test_regression_auth_and_profile(client: TestClient) -> None:
    print("\n--- 回归：认证与个人资料 ---")

    user = _register(client, "carol_reg")
    check("token" in user and user["user"]["role"] == "user", "注册返回 token 且强制 role=user")

    r = client.post(
        "/api/auth/login",
        json={"username": "carol_reg", "password": "Str0ng-Pass"},
    )
    check(r.status_code == 200, f"登录成功（实际 {r.status_code}）")

    r = client.post(
        "/api/auth/login", json={"username": "carol_reg", "password": "wrong-pass"}
    )
    check(r.status_code == 401, f"错误密码 → 401（实际 {r.status_code}）")

    r = client.post(
        "/api/auth/register",
        json={"username": "carol_reg", "password": "Str0ng-Pass"},
    )
    check(r.status_code == 400, f"重复用户名 → 400（实际 {r.status_code}）")

    auth = _headers(user["token"])
    r = client.get("/api/user/profile", headers=auth)
    check(r.status_code == 200 and "password_hash" not in r.text, "资料接口不回传密码哈希")

    r = client.put("/api/user/profile", json={"nickname": "新昵称"}, headers=auth)
    check(
        r.status_code == 200 and r.json().get("nickname") == "新昵称",
        f"修改昵称生效（实际 {r.status_code}）",
    )

    check(
        client.get("/api/user/profile").status_code == 401,
        "无 token 访问资料接口 → 401",
    )


def test_regression_admin_guard(client: TestClient) -> None:
    print("\n--- 回归：管理端权限闸门 ---")

    plain = _register(client, "dave_guard")
    r = client.get("/api/admin/users", headers=_headers(plain["token"]))
    check(r.status_code == 403, f"普通用户访问 admin 接口 → 403（实际 {r.status_code}）")

    admin = user_service.create_user("admin_guard", "Str0ng-Pass", role="admin")
    from app.middleware.auth import create_access_token

    admin_token = create_access_token({"sub": admin["id"], "role": "admin"})
    r = client.get("/api/admin/users", headers=_headers(admin_token))
    check(r.status_code == 200, f"admin 访问 admin 接口 → 200（实际 {r.status_code}）")
    r = client.get("/api/admin/prompts", headers=_headers(admin_token))
    check(r.status_code == 200 and len(r.json()["prompts"]) == 3, "提示词列表返回 3 条默认项")


def main() -> int:
    # 建表与 checkpointer 由 TestClient 的 lifespan 负责，此处不重复初始化
    with TestClient(app, raise_server_exceptions=False) as client:
        test_p0_3_session_save_contract(client)
        test_p0_2_session_thread_mapping(client)
        test_p0_1_nginx_ws_proxy()
        test_e2e_ws_chat_roundtrip(client)
        test_regression_auth_and_profile(client)
        test_regression_admin_guard(client)

    print(f"\n通过 {_PASS} 项，失败 {len(_FAIL)} 项")
    for item in _FAIL:
        print(f"  FAILED: {item}")
    print("结果:", "全部通过" if not _FAIL else "存在失败项")
    return 0 if not _FAIL else 1


if __name__ == "__main__":
    raise SystemExit(main())
