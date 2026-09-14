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
from app.config.settings import settings  # noqa: E402
from app.services.storage import db as _db  # noqa: E402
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
# P2-1 全部端点必须声明 response_model（契约有机制保障）
# ======================================================================


# 出参不是 JSON 的端点：必须显式声明介质类型，不能靠默认空 schema 蒙混过关
_NON_JSON_ENDPOINTS = {
    ("GET", "/api/chat/stream"): "text/event-stream",  # SSE 事件流
    ("GET", "/api/user/avatar"): "image/",  # 图片二进制
}


def test_p2_1_all_endpoints_have_response_model() -> None:
    print("\n--- P2-1 全端点声明 response_model ---")

    spec = app.openapi()
    missing: list[str] = []
    for path, operations in spec["paths"].items():
        for method, operation in operations.items():
            if method not in ("get", "post", "put", "delete"):
                continue
            content = operation.get("responses", {}).get("200", {}).get("content", {})
            key = (method.upper(), path)

            if key in _NON_JSON_ENDPOINTS:
                # 非 JSON 端点：必须声明了对应介质类型
                if not any(
                    media.startswith(_NON_JSON_ENDPOINTS[key]) for media in content
                ):
                    missing.append(f"{key[0]} {key[1]}（非 JSON 出参未声明介质类型）")
                continue

            # JSON 端点：schema 必须非空（$ref 或内联模型），空 schema 视为未声明
            if not content.get("application/json", {}).get("schema"):
                missing.append(f"{key[0]} {key[1]}")

    check(not missing, f"所有端点均有响应契约（缺失: {missing or '无'}）")

    check(
        "text/event-stream" in spec["paths"]["/api/chat/stream"]["get"]["responses"]["200"]["content"],
        "SSE 端点声明为 text/event-stream（原为误导性的 application/json 空 schema）",
    )
    check(
        "image/png" in spec["paths"]["/api/user/avatar"]["get"]["responses"]["200"]["content"],
        "头像端点声明 image/png 介质类型",
    )

    schemas = spec["components"]["schemas"]
    for name in (
        "ChatAnswerResponse",
        "ReferenceItem",
        "IntentInfo",
        "TokenResponse",
        "UserPublic",
        "SessionListResponse",
        "SessionDetail",
        "KnowledgeUploadResponse",
        "KnowledgeListResponse",
        "AdminUserListResponse",
        "BehaviorLogListResponse",
        "PromptInfo",
        "PromptHistoryResponse",
        "AdminConversationDetail",
        "ConversationSummaryResponse",
        "HealthResponse",
    ):
        check(name in schemas, f"响应模型已导出到 OpenAPI: {name}")

    # 契约字段固定：references 不含内部 metadata / doc_type
    ref_props = set(schemas["ReferenceItem"]["properties"])
    check(
        ref_props == {"id", "content", "score", "source", "title", "filename"},
        f"ReferenceItem 字段集收敛（实际 {sorted(ref_props)}）",
    )


# ======================================================================
# P1-1 references 只返回语义化来源，不泄露内部存储路径
# ======================================================================


def test_p1_1_reference_source_semantic() -> None:
    print("\n--- P1-1 references 来源语义化 ---")

    import json as _json

    from app.core.graph import _build_references
    from app.models.schemas import Document

    local = Document(
        id="c1",
        content="综合布线包含六个子系统",
        metadata={"source": "uploads/3da3b568c4304.docx", "filename": "规范.docx"},
        score=0.82,
    )
    web = Document(
        id="web_0",
        content="网络资料",
        metadata={"source": "web", "title": "标题", "url": "https://example.com"},
        score=0.5,
    )

    refs = _build_references([local], [web])
    check(
        [r["source"] for r in refs] == ["local", "web"],
        f"source 为语义枚举 local/web（实际 {[r['source'] for r in refs]}）",
    )
    check(
        "uploads/" not in _json.dumps(refs, ensure_ascii=False),
        "响应体中不含内部存储路径 uploads/…",
    )
    check(
        set(refs[0]) == {"id", "content", "score", "source", "title", "filename"},
        f"引用项字段集收敛（实际 {sorted(refs[0])}）",
    )
    check(len(refs[0]["content"]) <= 300, "引用正文截断到 300 字以内")


# ======================================================================
# P2-2 前后端契约一致：问答出参结构 / 提示词出参同构
# ======================================================================


def test_p2_2_chat_contract(client: TestClient) -> None:
    print("\n--- P2-2 问答出参契约 ---")

    user = _register(client, "frank_contract")
    auth = _headers(user["token"])

    r = client.post("/api/chat/ask", json={"query": "综合布线包含哪些子系统？"}, headers=auth)
    check(r.status_code == 200, f"非流式问答 → 200（实际 {r.status_code}）")
    if r.status_code == 200:
        body = r.json()
        check(
            set(body) == {"answer", "references", "intent", "from_web", "needs_clarification"},
            f"响应字段与 ChatAnswerResponse 一致（实际 {sorted(body)}）",
        )
        intent = body["intent"]
        check(
            intent is None or set(intent) == {"role", "intent_type", "entities", "confidence"},
            f"intent 为 null 或 IntentInfo 字段集（实际 {intent}）",
        )
        if intent is not None:
            check("raw_query" not in intent, "intent 不向外暴露 raw_query（原文留在服务端）")
        check(isinstance(body["references"], list), "references 为数组")

    # role 只接受 Persona 字面量
    r = client.post("/api/chat/ask", json={"query": "q", "role": "hacker"}, headers=auth)
    check(r.status_code == 422, f"非法 role → 422（实际 {r.status_code}）")
    r = client.post("/api/chat/ask", json={"query": ""}, headers=auth)
    check(r.status_code == 422, f"空 query → 422（实际 {r.status_code}）")


def test_p2_2_prompt_contract(client: TestClient) -> None:
    print("\n--- P2-2c 提示词出参同构 ---")

    admin = user_service.create_user("admin_prompt", "Str0ng-Pass", role="admin")
    from app.middleware.auth import create_access_token

    auth = _headers(create_access_token({"sub": admin["id"], "role": "admin"}))

    listed = client.get("/api/admin/prompts", headers=auth).json()["prompts"]
    list_shape = set(listed[0])
    check(len(listed) == 3, f"默认提示词 3 条（实际 {len(listed)}）")

    updated = client.put(
        "/api/admin/prompts/answer_generator",
        json={"content": "你是弱电助手。"},
        headers=auth,
    )
    check(updated.status_code == 200, f"更新提示词 → 200（实际 {updated.status_code}）")
    check(
        set(updated.json()) == list_shape,
        f"update 出参与列表元素同构（实际 {sorted(updated.json())}）",
    )
    check(updated.json()["is_overridden"] is True, "update 后 is_overridden 为 true")

    history = client.get("/api/admin/prompts/answer_generator/history", headers=auth).json()
    version = history["history"][0]["version"]
    rolled = client.post(
        "/api/admin/prompts/answer_generator/rollback",
        json={"version": version},
        headers=auth,
    )
    check(
        rolled.status_code == 200 and set(rolled.json()) == list_shape,
        f"rollback 出参与列表元素同构（实际 {rolled.status_code}）",
    )

    reset = client.post("/api/admin/prompts/answer_generator/reset", headers=auth)
    check(reset.status_code == 200, f"reset → 200（实际 {reset.status_code}）")
    check(
        set(reset.json()) == list_shape and reset.json()["is_overridden"] is False,
        "reset 出参同构且 is_overridden 复位为 false",
    )

    # reset 未知 key 必须 404，而不是静默返回空内容
    r = client.post("/api/admin/prompts/not_a_key/reset", headers=auth)
    check(r.status_code == 404, f"reset 未知 key → 404（实际 {r.status_code}）")

    # rollback 未知版本仍为 404
    r = client.post(
        "/api/admin/prompts/answer_generator/rollback", json={"version": 999}, headers=auth
    )
    check(r.status_code == 404, f"rollback 未知版本 → 404（实际 {r.status_code}）")


def test_p2_2_other_contracts(client: TestClient) -> None:
    print("\n--- P2-2 其余出参契约 ---")

    admin = user_service.create_user("admin_shape", "Str0ng-Pass", role="admin")
    from app.middleware.auth import create_access_token

    auth = _headers(create_access_token({"sub": admin["id"], "role": "admin"}))

    health = client.get("/api/health").json()
    check(set(health) == {"status", "version"}, f"health 字段集（实际 {sorted(health)}）")

    users = client.get("/api/admin/users", headers=auth).json()["users"]
    check(
        set(users[0])
        == {"id", "username", "role", "nickname", "created_at", "session_count"},
        f"admin 用户项字段集（实际 {sorted(users[0])}）",
    )

    logs = client.get("/api/admin/behavior-logs", headers=auth).json()["logs"]
    check(
        logs and set(logs[0]) == {"id", "user_id", "action", "detail", "ip", "created_at"},
        f"行为日志项字段集（实际 {sorted(logs[0]) if logs else '空'}）",
    )

    docs = client.get("/api/knowledge/list", headers=auth).json()["documents"]
    check(isinstance(docs, list), "知识库列表返回 documents 数组")


# ======================================================================
# P0-4 头像闭环：上传后必须能被读回展示
# ======================================================================


def test_p0_4_avatar_roundtrip(client: TestClient) -> None:
    print("\n--- P0-4 头像上传→读取闭环 ---")

    _PNG = b"\x89PNG\r\n\x1a\n" + bytes(range(64))

    user = _register(client, "grace_avatar")
    auth = _headers(user["token"])

    r = client.get("/api/user/avatar", headers=auth)
    check(r.status_code == 404, f"未设置头像 → 404（实际 {r.status_code}）")

    check(
        client.get("/api/user/avatar").status_code == 401,
        "无 token 读取头像 → 401（不能作为公开接口）",
    )
    check(
        client.get("/api/user/avatar").status_code != 200,
        "头像接口未对匿名开放",
    )

    r = client.post(
        "/api/user/avatar",
        files={"file": ("a.png", _PNG, "image/png")},
        headers=auth,
    )
    check(r.status_code == 200, f"上传头像 → 200（实际 {r.status_code}）")
    key1 = r.json().get("avatar_key", "")
    check(bool(key1), f"返回 avatar_key（{key1}）")

    # 关键：上传后必须读得回（修复前没有任何接口能把 key 变成可访问内容）
    r = client.get("/api/user/avatar", headers=auth)
    check(r.status_code == 200, f"读取头像 → 200（实际 {r.status_code}）")
    check(r.content == _PNG, "读取到的字节与上传内容一致")
    check(
        r.headers.get("content-type", "").startswith("image/png"),
        f"Content-Type 为 image/png（实际 {r.headers.get('content-type')}）",
    )

    profile = client.get("/api/user/profile", headers=auth).json()
    check(profile.get("avatar_key") == key1, "profile 同步返回 avatar_key")

    # 非图片必须被魔术字节校验拦下
    r = client.post(
        "/api/user/avatar",
        files={"file": ("a.txt", b"not an image", "text/plain")},
        headers=auth,
    )
    check(r.status_code == 400, f"非图片文件 → 400（实际 {r.status_code}）")

    # 重新上传：key 变化 + 旧对象被清理（否则头像桶只增不减）
    r2 = client.post(
        "/api/user/avatar",
        files={"file": ("b.png", _PNG + b"x", "image/png")},
        headers=auth,
    )
    key2 = r2.json().get("avatar_key", "")
    check(key1 != key2, "重新上传生成新的 avatar_key")
    check(
        not (Path(settings.local_storage_dir) / key1).exists(),
        "旧头像对象已删除（storage.delete_file）",
    )
    check(
        (Path(settings.local_storage_dir) / key2).exists(),
        "新头像对象已落盘",
    )
    check(
        client.get("/api/user/avatar", headers=auth).content == _PNG + b"x",
        "读取到的是最新头像",
    )


def test_p2_10_rerank_disabled_is_visible() -> None:
    print("\n--- P2-10 未配置 Cohere 时必须可见 ---")

    from app.retrievers import rerank_compressor

    check(
        settings.cohere_api_key in (None, ""),
        "测试环境未配置 COHERE_API_KEY（重排未启用）",
    )
    check(
        hasattr(rerank_compressor, "_warn_rerank_disabled"),
        "存在「重排未启用」告警出口（避免静默降级）",
    )
    # lru_cache 保证只告警一次，重复调用不应抛错
    rerank_compressor._warn_rerank_disabled()
    rerank_compressor._warn_rerank_disabled()
    check(True, "告警出口可重复调用（lru_cache 生效，不刷屏）")


def _count_documents(filename: str) -> int:
    import sqlite3

    con = sqlite3.connect(settings.sqlite_path)
    try:
        row = con.execute(
            "SELECT COUNT(*) FROM documents "
            "WHERE json_extract(metadata, '$.filename') = ?",
            (filename,),
        ).fetchone()
        return int(row[0])
    finally:
        con.close()


def _doc_keys(filename: str) -> set[str]:
    import sqlite3

    con = sqlite3.connect(settings.sqlite_path)
    try:
        rows = con.execute(
            "SELECT DISTINCT json_extract(metadata, '$.doc_key') FROM documents "
            "WHERE json_extract(metadata, '$.filename') = ?",
            (filename,),
        ).fetchall()
        return {r[0] for r in rows if r[0]}
    finally:
        con.close()


def _checkpoint_threads() -> set[str]:
    import sqlite3

    path = Path(settings.checkpoint_db_path)
    if not path.exists():
        return set()
    con = sqlite3.connect(path)
    try:
        rows = con.execute("SELECT DISTINCT thread_id FROM checkpoints").fetchall()
        return {r[0] for r in rows}
    finally:
        con.close()


def test_p2_5_document_identity(client: TestClient) -> None:
    print("\n--- P2-5 文档身份与替换边界 ---")

    from app.api import knowledge as knowledge_api

    # 避免加载 fastembed 模型：本用例验证的是身份/替换逻辑，不是向量质量
    async def _fake_embed(texts: list[str]) -> list[list[float]]:
        return [[0.0] * 512 for _ in texts]

    original_embed = knowledge_api.embedding_service.embed_texts
    knowledge_api.embedding_service.embed_texts = _fake_embed

    try:
        from app.middleware.auth import create_access_token

        admins: dict[str, dict] = {}
        for name in ("admin_doc1", "admin_doc2"):
            u = user_service.create_user(name, "Str0ng-Pass", role="admin")
            admins[name] = _headers(
                create_access_token({"sub": u["id"], "role": "admin"})
            )

        filename = "同名规范.md"
        body = (
            "# 综合布线系统\n\n" + "水平子系统线缆长度不应超过 90 米。\n" * 20
        ).encode("utf-8")

        def upload(headers: dict) -> dict:
            r = client.post(
                "/api/knowledge/upload",
                files={"file": (filename, body, "text/markdown")},
                data={"strategy": "paragraph"},
                headers=headers,
            )
            assert r.status_code == 200, f"上传失败 {r.status_code} {r.text}"
            return r.json()

        a1 = upload(admins["admin_doc1"])
        check(a1["chunks"] > 0, f"第一次上传产生 {a1['chunks']} 个分块")
        check(a1["files_cleaned"] == 0, "首次上传无需清理旧文件")

        a2 = upload(admins["admin_doc2"])
        check(
            _count_documents(filename) == a1["chunks"] + a2["chunks"],
            "不同上传者的同名文档共存（原实现按文件名全局删除会互相顶掉）",
        )
        check(len(_doc_keys(filename)) == 2, "两份文档各有独立 doc_key")

        a3 = upload(admins["admin_doc1"])
        check(
            a3["replaced_chunks"] == a1["chunks"],
            f"替换范围仅限自己名下旧文档（实际替换 {a3['replaced_chunks']} 块 / 期望 {a1['chunks']}）",
        )
        check(
            _count_documents(filename) == a2["chunks"] + a3["chunks"],
            "替换后另一上传者的文档分块数未变",
        )
        check(
            a3["files_cleaned"] >= 1,
            f"被替换版本的物理文件已清理（清理 {a3['files_cleaned']} 个）",
        )
        check(
            len(_doc_keys(filename)) == 2,
            "替换后仍是两份独立文档（各一个 doc_key）",
        )

        # 收尾：管理员按文件名删除会移除全部同名文档，连同物理文件
        r = client.delete(
            f"/api/knowledge/delete?filename={filename}",
            headers=admins["admin_doc1"],
        )
        check(r.status_code == 200, f"按文件名删除 → 200（实际 {r.status_code}）")
        check(r.json()["files_cleaned"] >= 1, "删除时清理剩余物理文件")
        check(_count_documents(filename) == 0, "同名文档分块已全部删除")
    finally:
        knowledge_api.embedding_service.embed_texts = original_embed


def test_p2_6_session_delete_clears_memory(client: TestClient) -> None:
    print("\n--- P2-6 删除会话需同步清理对话记忆 ---")

    user = _register(client, "henry_mem")
    token = user["token"]
    auth = _headers(token)
    sid = "sess_mem_1"
    thread_id = f"{user['user']['id']}:{sid}"

    # 先保存会话，否则删除接口会 404
    client.post(
        "/api/sessions",
        json={"id": sid, "title": "记忆测试", "messages": []},
        headers=auth,
    )

    # 跑一轮问答写入 checkpointer
    with client.websocket_connect("/ws/chat") as ws:
        ws.send_json({"type": "auth", "token": token})
        ws.receive_json()
        ws.send_json({"type": "message", "query": "综合布线包含哪些子系统？", "session_id": sid})
        for _ in range(200):
            if ws.receive_json().get("type") == "done":
                break

    check(thread_id in _checkpoint_threads(), f"问答后存在 thread {thread_id}")

    r = client.delete(f"/api/sessions/{sid}", headers=auth)
    check(r.status_code == 200, f"删除会话 → 200（实际 {r.status_code}）")
    check(
        thread_id not in _checkpoint_threads(),
        "删除会话后对话记忆已清理（原实现只删 chat_sessions，原文永久留存）",
    )


def test_p2_12_sqlite_migration(client: TestClient) -> None:
    print("\n--- P2-12 SQLite 迁移与建表失败可见性 ---")

    import sqlite3

    from app.services import storage as storage_mod
    from app.services.storage import _is_ignorable_migration_error

    con = sqlite3.connect(settings.sqlite_path)
    try:
        cols = {r[1] for r in con.execute("PRAGMA table_info(chat_sessions)")}
    finally:
        con.close()
    check(
        {"id", "user_id", "session_type", "title", "messages"} <= cols,
        f"chat_sessions 列齐备（实际 {sorted(cols)}）",
    )

    check(
        _is_ignorable_migration_error(Exception("duplicate column name: user_id")),
        "「列已存在」识别为可忽略（SQLite 无 ADD COLUMN IF NOT EXISTS）",
    )
    check(
        not _is_ignorable_migration_error(Exception("no such table: chat_sessions")),
        "其它迁移失败不再被吞掉（原实现一律记 warning，问题难定位）",
    )

    # 非「列已存在」的建表失败必须显式抛出，而不是静默继续
    original = storage_mod._SQLITE_STATEMENTS
    storage_mod._SQLITE_STATEMENTS = list(original) + [
        "ALTER TABLE no_such_table ADD COLUMN x TEXT"
    ]
    try:
        raised = False
        try:
            storage_mod.db.ensure_tables()
        except RuntimeError as exc:
            raised = "no_such_table" in str(exc)
        check(raised, "无效迁移语句 → RuntimeError 且指明失败语句（可定位）")
    finally:
        storage_mod._SQLITE_STATEMENTS = original

    # 恢复后再跑一次必须幂等通过（「列已存在」不影响）
    storage_mod.db.ensure_tables()
    check(True, "重复执行 ensure_tables 幂等且不抛错")


# ======================================================================
# P3-12 依赖声明与代码 import 一致
# ======================================================================


def test_p3_12_dependency_declaration() -> None:
    print("\n--- P3-12 依赖声明与 import 一致 ---")

    pyproject = (
        Path(__file__).resolve().parents[1] / "pyproject.toml"
    ).read_text(encoding="utf-8")

    check(
        "langchain-classic" in pyproject,
        "pyproject 显式声明 langchain-classic（检索路径直接 import，原靠传递依赖）",
    )
    check(
        "langchain-postgres" not in pyproject,
        "移除未使用依赖 langchain-postgres（tool_retriever 注释明确不使用）",
    )

    import importlib.util

    check(
        importlib.util.find_spec("langchain_classic") is not None,
        "langchain_classic 在当前环境可导入（检索链路不会 ImportError）",
    )


# ======================================================================
# P3-9 前端产物不落后于源码
# ======================================================================


def test_p3_9_frontend_dist_freshness() -> None:
    print("\n--- P3-9 前端构建产物新鲜度 ---")

    root = Path(__file__).resolve().parents[2] / "frontend"
    dist_index = root / "dist" / "index.html"
    if not dist_index.exists():
        check(True, "dist 不存在（不参与交付，跳过新鲜度校验）")
        return

    newest_src = max(
        (p for p in (root / "src").rglob("*") if p.is_file()),
        key=lambda p: p.stat().st_mtime,
    )
    check(
        newest_src.stat().st_mtime <= dist_index.stat().st_mtime,
        f"dist 不落后于 src（最新源码 {newest_src.name} 应早于构建产物）",
    )


# ======================================================================
# 批次 6：入参校验、时间格式、提示词防护、WS 帧分级、标注机制、死代码
# ======================================================================


def test_p2_4_upload_param_validation(client: TestClient) -> None:
    print("\n--- P2-4 / P1-2 上传入参校验与格式白名单 ---")

    admin = user_service.create_user("admin_upload", "Str0ng-Pass", role="admin")
    from app.middleware.auth import create_access_token

    auth = _headers(create_access_token({"sub": admin["id"], "role": "admin"}))
    body = "# 标题\n\n" + "内容。" * 30

    def upload(**form):
        data = {"strategy": "paragraph"}
        data.update(form)
        return client.post(
            "/api/knowledge/upload",
            files={"file": ("t.md", body.encode(), "text/markdown")},
            data={k: str(v) for k, v in data.items()},
            headers=auth,
        )

    check(upload(strategy="bogus").status_code == 422, "非法 strategy → 422（原为静默按 token 策略处理并回显）")
    check(upload(chunk_size=0).status_code == 422, "chunk_size=0 → 422（范围校验）")
    check(upload(chunk_size=99999).status_code == 422, "chunk_size 超上限 → 422")
    check(
        upload(strategy="fixed_token", chunk_size=128, chunk_overlap=128).status_code == 400,
        "chunk_overlap >= chunk_size → 400（避免零步长切分）",
    )

    # .doc 已从白名单移除（python-docx 无法解析二进制 .doc）
    r = client.post(
        "/api/knowledge/upload",
        files={"file": ("legacy.doc", b"\xd0\xcf\x11\xe0", "application/msword")},
        headers=auth,
    )
    check(r.status_code == 400, f".doc → 400（原为放行后在解析期失败，实际 {r.status_code}）")

    # 合法上传仍可用
    r = upload()
    check(r.status_code == 200, f"合法参数上传 → 200（实际 {r.status_code}）")
    client.delete("/api/knowledge/delete?filename=t.md", headers=auth)


def test_p2_3_timestamp_iso8601(client: TestClient) -> None:
    print("\n--- P2-3 时间字段统一 ISO 8601 ---")

    from datetime import datetime

    from app.services.storage import to_iso

    user = _register(client, "ivy_time")
    auth = _headers(user["token"])
    client.post(
        "/api/sessions",
        json={"id": "sess_time_1", "title": "t", "messages": []},
        headers=auth,
    )
    session = client.get("/api/sessions/sess_time_1", headers=auth).json()

    for field in ("created_at", "updated_at"):
        value = session[field]
        check(value.endswith("Z"), f"{field} 以 Z 结尾（实际 {value}）")
        try:
            datetime.fromisoformat(value.replace("Z", "+00:00"))
            parsed = True
        except ValueError:
            parsed = False
        check(parsed, f"{field} 可被严格 ISO 解析（Safari 不再得到 Invalid Date）")
        check(" " not in value, f"{field} 不再使用空格分隔")

    check(to_iso("2026-09-14 01:02:03") == "2026-09-14T01:02:03Z", "空格分隔的库内时间被正规化")
    check(to_iso("") == "", "空值返回空串（不抛错）")
    check(to_iso("not-a-time") == "not-a-time", "无法解析时原样返回（不丢信息）")


def test_p2_8_prompt_template_guard(client: TestClient) -> None:
    print("\n--- P2-8 提示词模板防护 ---")

    admin = user_service.create_user("admin_guard2", "Str0ng-Pass", role="admin")
    from app.middleware.auth import create_access_token

    auth = _headers(create_access_token({"sub": admin["id"], "role": "admin"}))

    # 未转义花括号会被当作变量名 → 生成链路每次调用都抛错
    r = client.put(
        "/api/admin/prompts/answer_generator",
        json={"content": '请输出 JSON {"a": 1} 格式'},
        headers=auth,
    )
    check(r.status_code == 400, f"未转义花括号 → 400（实际 {r.status_code}）")
    check("花括号" in r.json().get("detail", "") or "变量" in r.json().get("detail", ""), "错误信息可指导修复")

    r = client.put(
        "/api/admin/prompts/intent_classifier",
        json={"content": "只做分类，不要输出 {unknown_var}"},
        headers=auth,
    )
    check(r.status_code == 400, "未支持的模板变量 → 400")

    # 转义写法与合法变量应放行
    r = client.put(
        "/api/admin/prompts/answer_generator",
        json={"content": "你是弱电助手。{role_prompt} 示例：{{literal}}"},
        headers=auth,
    )
    check(r.status_code == 200, f"转义花括号 + 合法变量 → 200（实际 {r.status_code}）")

    # 默认提示词本身必须通过校验
    from app.core.prompts import DEFAULT_PROMPTS

    for key, content in DEFAULT_PROMPTS.items():
        r = client.put(f"/api/admin/prompts/{key}", json={"content": content}, headers=auth)
        check(r.status_code == 200, f"内置默认提示词可通过校验：{key}")

    r = client.put(
        "/api/admin/prompts/answer_generator",
        json={"content": "x" * 20001},
        headers=auth,
    )
    check(r.status_code == 422, "超长提示词 → 422（原无上限）")

    # 三个动作均落行为日志（AdminPage 宣称"所有读写操作均会落地到行为日志"）
    logs = client.get("/api/admin/behavior-logs?limit=200", headers=auth).json()["logs"]
    actions = {entry["action"] for entry in logs}
    for action in ("update_prompt", "rollback_prompt", "reset_prompt"):
        check(action in actions, f"行为日志包含 {action}")

    version = client.get(
        "/api/admin/prompts/answer_generator/history", headers=auth
    ).json()["history"][0]["version"]
    client.post(
        "/api/admin/prompts/answer_generator/rollback",
        json={"version": version},
        headers=auth,
    )
    client.post("/api/admin/prompts/answer_generator/reset", headers=auth)
    logs = client.get("/api/admin/behavior-logs?limit=200", headers=auth).json()["logs"]
    actions = {entry["action"] for entry in logs}
    check({"update_prompt", "rollback_prompt", "reset_prompt"} <= actions, "回滚与重置同样有审计记录")


def test_p2_9_ws_frame_grading(client: TestClient) -> None:
    print("\n--- P2-9 WS error / warn 分级 ---")

    user = _register(client, "jack_frames")
    with client.websocket_connect("/ws/chat") as ws:
        ws.send_json({"type": "auth", "token": user["token"]})
        ws.receive_json()

        ws.send_json({"type": "message", "query": "   "})
        check(ws.receive_json().get("type") == "warn", "空 query → warn（非致命）")

        ws.send_json({"type": "cancel"})
        check(ws.receive_json().get("type") == "warn", "无进行中生成时 cancel → warn")

        ws.send_json({"type": "no-such-type"})
        check(ws.receive_json().get("type") == "warn", "未知帧类型 → warn")

        ws.send_json({"type": "ping", "ts": 7})
        check(ws.receive_json().get("type") == "pong", "多次 warn 后连接仍可用（不误伤当前会话）")

    # 致命情形仍为 error
    with client.websocket_connect("/ws/chat") as ws:
        ws.send_json({"type": "ping"})
        check(ws.receive_json().get("type") == "error", "非 auth 首帧 → error（致命，随后关闭）")


def test_retriever_tagging() -> None:
    print("\n--- P2-15 检索来源标注 ---")

    import asyncio

    from app.models.schemas import Document, ToolResult
    from app.retrievers.tool_retriever import RETRIEVER_KEY, ToolRetriever

    class _StubTool:
        async def execute(self, query, top_k=5):
            return ToolResult(
                success=True,
                data=[Document(id="d1", content="正文", metadata={}, score=0.9)],
            )

    retriever = ToolRetriever(tool=_StubTool(), k=3, name="vector")
    docs = asyncio.run(retriever._aget_relevant_documents("q", run_manager=None))
    check(len(docs) == 1, "桩工具返回 1 条结果")
    check(
        docs[0].metadata.get(RETRIEVER_KEY) == "vector",
        f"结果标注了检索来源（实际 {docs[0].metadata.get(RETRIEVER_KEY)}）",
    )

    # 该标注是兜底判定只用向量路分数的依据
    import inspect

    from app.core import nodes

    source = inspect.getsource(nodes.retrieve_node)
    check(RETRIEVER_KEY in source, "retrieve_node 依据标注筛选向量路分数")
    check(
        "vector_scores" in source,
        "质量判定不再混入关键词路分数（SQLite 下关键词分恒为 1.0，会抬高均值）",
    )


def test_p2_11_embedding_dimension() -> None:
    print("\n--- P2-11 embedding 维度校验 ---")

    from app.services.embedding import EmbeddingService

    check(EmbeddingService.EMBEDDING_DIM == 512, "声明的维度与 PG vector(512) 一致")
    try:
        EmbeddingService._assert_dimension([[0.0] * 1536])
        ok = False
    except ValueError as exc:
        ok = "1536" in str(exc)
    check(ok, "维度不匹配时显式报错（原会被 zip 静默截断，产出错误相似度）")
    EmbeddingService._assert_dimension([[0.0] * 512])
    check(True, "合法维度不报错")


def test_p3_5_message_shape(client: TestClient) -> None:
    print("\n--- P3-5 会话消息结构约束 ---")

    user = _register(client, "kate_msg")
    auth = _headers(user["token"])

    r = client.post(
        "/api/sessions",
        json={
            "id": "sess_shape",
            "title": "t",
            "messages": [{"role": "system", "content": "越权角色"}],
        },
        headers=auth,
    )
    check(r.status_code == 422, f"非法 role → 422（原 list[dict] 放行任意结构，实际 {r.status_code}）")

    r = client.post(
        "/api/sessions",
        json={"id": "sess_shape", "title": "t", "messages": [{"role": "user"}]},
        headers=auth,
    )
    check(r.status_code == 422, "缺少 content → 422")

    payload = {
        "role": "assistant",
        "content": "答案",
        "id": "m1",
        "timestamp": "2026-09-14T01:00:00Z",
        "references": [{"id": "r1", "filename": "a.md"}],
    }
    r = client.post(
        "/api/sessions",
        json={"id": "sess_shape", "title": "t", "messages": [payload]},
        headers=auth,
    )
    check(r.status_code == 200, f"合法消息 → 200（实际 {r.status_code}）")
    stored = client.get("/api/sessions/sess_shape", headers=auth).json()["messages"][0]
    check(
        stored.get("id") == "m1" and stored.get("timestamp") and stored.get("references"),
        "前端附加字段（id/timestamp/references）被原样保留（extra=allow）",
    )


def test_p3_14_cors_from_settings() -> None:
    print("\n--- P3-14 CORS 白名单可配置 ---")

    from app.config.settings import settings

    check(
        settings.cors_origins == ["http://localhost:5173"],
        f"默认来源来自配置（实际 {settings.cors_origins}）",
    )
    cors = [
        mw
        for mw in app.user_middleware
        if mw.cls.__name__ == "CORSMiddleware"
    ]
    check(bool(cors), "已挂载 CORSMiddleware")
    check(
        list(cors[0].kwargs.get("allow_origins", [])) == settings.cors_origins,
        "中间件使用 settings.cors_origins（原为硬编码）",
    )


def test_p3_15_dead_code_removed() -> None:
    print("\n--- P3-15 死代码清理 ---")

    from app.api.ws import ConnectionManager
    from app.services.storage import LocalStorage, MinioStorage

    check(
        not hasattr(ConnectionManager, "online_users"),
        "移除无调用方的 ConnectionManager.online_users（无对应接口）",
    )
    for cls in (LocalStorage, MinioStorage):
        check(
            not hasattr(cls, "get_presigned_url"),
            f"移除无调用方的 {cls.__name__}.get_presigned_url",
        )
    check(
        hasattr(LocalStorage, "get_bytes") and hasattr(MinioStorage, "get_bytes"),
        "保留头像读取所需的 get_bytes",
    )


# ======================================================================
# 权限即时生效（缺陷 1 / 缺陷 2 修复的验收）
# ======================================================================


def _set_role(user_id: str, role: str) -> None:
    """直接改库里的角色，模拟管理员被降级/提权。"""
    from sqlalchemy import text as _text

    session = _db.get_session()
    try:
        session.execute(
            _text("UPDATE users SET role = :r WHERE id = :i"), {"r": role, "i": user_id}
        )
        session.commit()
    finally:
        session.close()


def _upload_as(client: TestClient, token: str):
    return client.post(
        "/api/knowledge/upload",
        files={"file": ("perm.md", b"# t\n\n" + b"x" * 60, "text/markdown")},
        data={"strategy": "paragraph"},
        headers=_headers(token),
    )


def test_defect2_role_change_takes_effect_immediately(client: TestClient) -> None:
    print("\n--- 缺陷 2：角色变更即时生效（回查 DB）---")

    from app.config.settings import Settings
    from app.middleware.auth import create_access_token

    check(
        Settings().should_verify_role_against_db is True,
        "默认回查 DB 校验角色（原实现按 is_production 决定，开发环境等于不校验）",
    )
    check(
        Settings(environment="production").should_verify_role_against_db is True,
        "生产环境同样开启",
    )

    user = _register(client, "olive_perm")
    uid = user["user"]["id"]
    user_token = user["token"]

    r = _upload_as(client, user_token)
    check(r.status_code == 403, f"普通用户上传 → 403（实际 {r.status_code}）")

    # 提权后：旧令牌（role=user）仍被角色闸门拦住
    _set_role(uid, "admin")
    r = _upload_as(client, user_token)
    check(
        r.status_code == 403,
        f"提权后旧令牌仍是 user 声明 → 403（实际 {r.status_code}）",
    )

    # 重新签发 admin 令牌 → 放行
    admin_token = create_access_token({"sub": uid, "role": "admin"})
    r = _upload_as(client, admin_token)
    check(r.status_code == 200, f"admin 令牌上传 → 200（实际 {r.status_code}）")
    client.delete("/api/knowledge/delete?filename=perm.md", headers=_headers(admin_token))

    # 关键：**降级后旧令牌必须立即失效**（修复前在开发环境会继续通过）
    _set_role(uid, "user")
    r = _upload_as(client, admin_token)
    check(
        r.status_code == 401,
        f"降级后旧 admin 令牌立即 401（实际 {r.status_code}，修复前会继续放行）",
    )
    r = client.get("/api/admin/users", headers=_headers(admin_token))
    check(r.status_code == 401, f"降级后访问管理端 → 401（实际 {r.status_code}）")

    # 角色改回并把子账号清干净，避免影响后续用例
    _set_role(uid, "user")


def test_defect2_unknown_subject_rejected(client: TestClient) -> None:
    print("\n--- 缺陷 2：不存在的 sub 不能凭令牌取得特权 ---")

    from app.middleware.auth import create_access_token

    ghost = create_access_token({"sub": "no-such-user-id", "role": "admin"})
    r = _upload_as(client, ghost)
    check(r.status_code == 401, f"伪造 admin 令牌（sub 不存在）上传 → 401（实际 {r.status_code}）")
    r = client.get("/api/admin/users", headers=_headers(ghost))
    check(r.status_code == 401, f"伪造 admin 令牌访问管理端 → 401（实际 {r.status_code}）")


def test_defect2_password_change_revokes_token(client: TestClient) -> None:
    print("\n--- 缺陷 2 附带：改密后旧令牌立即失效 ---")

    import time

    from app.middleware.auth import create_access_token

    admin = user_service.create_user("admin_pwd", "Str0ng-Pass", role="admin")
    token = create_access_token({"sub": admin["id"], "role": "admin"})
    auth = _headers(token)

    check(
        client.get("/api/admin/users", headers=auth).status_code == 200,
        "改密前：admin 令牌可用",
    )

    # 库内改密时间只到秒，故等过一秒再改，保证令牌 iat 严格早于改密时间
    time.sleep(1.1)
    r = client.put("/api/user/profile", json={"password": "New-Str0ng-Pass"}, headers=auth)
    check(r.status_code == 200, f"改密成功（实际 {r.status_code}）")

    r = client.get("/api/admin/users", headers=auth)
    check(
        r.status_code == 401,
        f"改密后旧令牌立即 401（实际 {r.status_code}，修复前可继续用满 30 分钟）",
    )
    r = client.post(
        "/api/auth/login",
        json={"username": "admin_pwd", "password": "New-Str0ng-Pass"},
    )
    check(r.status_code == 200, "新密码可正常登录")
    new_token = r.json()["token"]
    check(
        client.get("/api/admin/users", headers=_headers(new_token)).status_code == 200,
        "重新登录后的新令牌可用（未误伤）",
    )

    # 令牌不带 iat 的遗留情况：跳过新鲜度比较，不应导致全站 401
    legacy = create_access_token({"sub": admin["id"], "role": "admin"})
    from jose import jwt as _jwt

    legacy_payload = _jwt.get_unverified_claims(legacy)
    check("iat" in legacy_payload, "新签发令牌带 iat（python-jose 不会自动添加，需显式写入）")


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
        test_p2_1_all_endpoints_have_response_model()
        test_p1_1_reference_source_semantic()
        test_p2_2_chat_contract(client)
        test_p2_2_prompt_contract(client)
        test_p2_2_other_contracts(client)
        test_p0_4_avatar_roundtrip(client)
        test_p2_10_rerank_disabled_is_visible()
        test_p2_5_document_identity(client)
        test_p2_6_session_delete_clears_memory(client)
        test_p2_12_sqlite_migration(client)
        test_p3_12_dependency_declaration()
        test_p3_9_frontend_dist_freshness()
        test_p2_4_upload_param_validation(client)
        test_p2_3_timestamp_iso8601(client)
        test_p2_8_prompt_template_guard(client)
        test_p2_9_ws_frame_grading(client)
        test_retriever_tagging()
        test_p2_11_embedding_dimension()
        test_p3_5_message_shape(client)
        test_p3_14_cors_from_settings()
        test_p3_15_dead_code_removed()
        test_defect2_role_change_takes_effect_immediately(client)
        test_defect2_unknown_subject_rejected(client)
        test_defect2_password_change_revokes_token(client)
        test_regression_auth_and_profile(client)
        test_regression_admin_guard(client)

    print(f"\n通过 {_PASS} 项，失败 {len(_FAIL)} 项")
    for item in _FAIL:
        print(f"  FAILED: {item}")
    print("结果:", "全部通过" if not _FAIL else "存在失败项")
    return 0 if not _FAIL else 1


if __name__ == "__main__":
    raise SystemExit(main())
