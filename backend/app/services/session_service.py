# backend/app/services/session_service.py
"""会话服务：会话持久化与查询。

安全要点：
- 所有权校验：所有读写均以 user_id 作为过滤条件，避免通过猜测 session_id
  读取或删除他人对话（IDOR）。
- 角色隔离（会话分离）：session_type 与调用方角色绑定 —— 普通用户只能看到
  自己的 user-type 会话，管理员在个人历史中只能看到自己的 admin-type 会话；
  `list_all` / `get_any` 不按角色过滤，供 /api/admin/* 的全局视图使用。

实现要点：保存采用「先 UPDATE，未命中再 INSERT」的应用层 UPSERT，
两侧条件都带 user_id + session_type，既保证幂等又不覆盖他人会话。
"""
import json

from sqlalchemy import text

from app.services.storage import db, json_param, to_iso


def _parse_messages(value) -> list:
    """SQLite 存 TEXT，PG 驱动直接返回 list —— 统一为 list。"""
    if isinstance(value, str):
        try:
            return json.loads(value)
        except (TypeError, ValueError):
            return []
    return value or []


def _role_to_type(role: str | None) -> str:
    """根据调用方角色决定 session_type，admin 与 user 的会话物理分离。"""
    return "admin" if role == "admin" else "user"


class SessionService:
    def save(
        self,
        session_id: str,
        user_id: str,
        title: str,
        messages: list,
        role: str | None = None,
    ) -> None:
        """保存会话：按 user_id + session_type 作所有权条件。

        `session_type` 默认由调用方角色推导，保证普通用户与管理员的会话
        互不干扰；历史会话（迁移前落库）保持原 user-type。
        """
        session_type = _role_to_type(role)
        params = {
            "id": session_id,
            "uid": user_id,
            "type": session_type,
            "title": (title or "新对话")[:255],
            "messages": json.dumps(messages or [], ensure_ascii=False),
        }
        session = db.get_session()
        try:
            updated = (
                session.execute(
                    text(f"""
                        UPDATE chat_sessions
                        SET title = :title,
                            messages = {json_param(":messages")},
                            updated_at = CURRENT_TIMESTAMP
                        WHERE id = :id AND user_id = :uid AND session_type = :type
                    """),
                    params,
                ).rowcount
                or 0
            )

            if updated == 0:
                owner = session.execute(
                    text(
                        "SELECT user_id, session_type FROM chat_sessions WHERE id = :id"
                    ),
                    {"id": session_id},
                ).first()
                if owner is not None:
                    # 该 id 已被他人占用：不覆盖他人数据，同时必须让调用方知晓。
                    # 原实现静默 return，接口仍回 {"status":"saved"}，使前端把
                    # 保存失败当成成功（详见代码审查 P0-3）。
                    raise ValueError("会话 ID 已被占用，请重新创建会话")
                session.execute(
                    text(f"""
                        INSERT INTO chat_sessions
                            (id, user_id, session_type, title, messages,
                             created_at, updated_at)
                        VALUES
                            (:id, :uid, :type, :title, {json_param(":messages")},
                             CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
                    """),
                    params,
                )
            session.commit()
        finally:
            session.close()

    def list_for_user(
        self, user_id: str, role: str | None = None, limit: int = 100
    ) -> list[dict]:
        """个人历史列表：按调用方角色过滤 session_type；返回消息数，不返回消息体。"""
        session_type = _role_to_type(role)
        session = db.get_session()
        try:
            rows = session.execute(
                text("""
                    SELECT id, title, session_type, messages, created_at, updated_at
                    FROM chat_sessions
                    WHERE user_id = :uid AND session_type = :type
                    ORDER BY updated_at DESC LIMIT :lim
                """),
                {"uid": user_id, "type": session_type, "lim": limit},
            ).fetchall()
        finally:
            session.close()

        return [
            {
                "id": row._mapping["id"],
                "title": row._mapping["title"],
                "session_type": row._mapping["session_type"],
                "message_count": len(_parse_messages(row._mapping["messages"])),
                "created_at": to_iso(row._mapping["created_at"]),
                "updated_at": to_iso(row._mapping["updated_at"]),
            }
            for row in rows
        ]

    def get(
        self, session_id: str, user_id: str, role: str | None = None
    ) -> dict | None:
        session_type = _role_to_type(role)
        session = db.get_session()
        try:
            row = session.execute(
                text("""
                    SELECT id, title, messages, session_type,
                           created_at, updated_at
                    FROM chat_sessions
                    WHERE id = :id AND user_id = :uid AND session_type = :type
                """),
                {"id": session_id, "uid": user_id, "type": session_type},
            ).first()
        finally:
            session.close()

        if row is None:
            return None
        m = row._mapping
        return {
            "id": m["id"],
            "title": m["title"],
            "messages": _parse_messages(m["messages"]),
            "session_type": m["session_type"],
            "created_at": to_iso(m["created_at"]),
            "updated_at": to_iso(m["updated_at"]),
        }

    def delete(
        self, session_id: str, user_id: str, role: str | None = None
    ) -> bool:
        session_type = _role_to_type(role)
        session = db.get_session()
        try:
            result = session.execute(
                text(
                    "DELETE FROM chat_sessions "
                    "WHERE id = :id AND user_id = :uid AND session_type = :type"
                ),
                {"id": session_id, "uid": user_id, "type": session_type},
            )
            session.commit()
            return (result.rowcount or 0) > 0
        finally:
            session.close()


    # ---------- 管理员视图（仅由 /api/admin/* 调用，需 admin 权限） ----------

    def list_all(self, limit: int = 100, user_id: str | None = None) -> list[dict]:
        """跨用户列出会话（含用户名、类型、消息数），可按用户过滤；不按角色过滤。"""
        sql = """
            SELECT s.id, s.user_id, u.username, s.title, s.session_type,
                   s.messages, s.created_at, s.updated_at
            FROM chat_sessions s
            LEFT JOIN users u ON u.id = s.user_id
        """
        params: dict = {"lim": limit}
        if user_id:
            sql += " WHERE s.user_id = :uid"
            params["uid"] = user_id
        sql += " ORDER BY s.updated_at DESC LIMIT :lim"

        session = db.get_session()
        try:
            rows = session.execute(text(sql), params).fetchall()
        finally:
            session.close()

        return [
            {
                "id": r._mapping["id"],
                "user_id": r._mapping["user_id"],
                "username": r._mapping["username"],
                "title": r._mapping["title"],
                "session_type": r._mapping["session_type"],
                "message_count": len(_parse_messages(r._mapping["messages"])),
                "created_at": to_iso(r._mapping["created_at"]),
                "updated_at": to_iso(r._mapping["updated_at"]),
            }
            for r in rows
        ]

    def get_any(self, session_id: str) -> dict | None:
        """读取任意会话（不校验所有权/角色，仅供 admin 接口）。"""
        session = db.get_session()
        try:
            row = session.execute(
                text("""
                    SELECT s.id, s.user_id, u.username, s.title, s.session_type,
                           s.messages, s.created_at, s.updated_at
                    FROM chat_sessions s
                    LEFT JOIN users u ON u.id = s.user_id
                    WHERE s.id = :id
                """),
                {"id": session_id},
            ).first()
        finally:
            session.close()

        if row is None:
            return None
        m = row._mapping
        messages = _parse_messages(m["messages"])
        return {
            "id": m["id"],
            "user_id": m["user_id"],
            "username": m["username"],
            "title": m["title"],
            "session_type": m["session_type"],
            "message_count": len(messages),
            "messages": messages,
            "created_at": to_iso(m["created_at"]),
            "updated_at": to_iso(m["updated_at"]),
        }


session_service = SessionService()
